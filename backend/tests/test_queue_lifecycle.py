from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from conftest import FixedModel
from textlab.app import create_app
from textlab.db import Database
from textlab.models.base import ModelInfo, ModelPrediction
from textlab.models.registry import ModelRegistry
from textlab.observability import RequestMetrics
from textlab.repository import TextLabRepository
from textlab.worker import Worker


def _client(repo, settings, registry):
    app = create_app(settings=settings, repository=repo, registry=registry)
    return TestClient(app)


def _item_payload(
    text: str,
    *,
    client_ref: str | None = None,
    model_version: str,
) -> dict[str, object]:
    return {
        "client_ref": client_ref,
        "text": text,
        "pii_summary": {},
        "redaction_policy": "rules-v1",
        "source_length": len(text),
        "model_version": model_version,
    }


def _create_repo_job(
    repo: TextLabRepository,
    session_id: UUID,
    texts: list[str],
    *,
    model_version: str,
    max_attempts: int = 3,
):
    return repo.create_job(
        session_id=session_id,
        idempotency_key=uuid4().hex,
        items=[
            _item_payload(text, client_ref=f"ref-{index}", model_version=model_version)
            for index, text in enumerate(texts)
        ],
        max_attempts=max_attempts,
    )


def _update_item(repo: TextLabRepository, item_id: str | UUID, sql: str, params=()):
    with repo.db.transaction() as connection:
        connection.execute(
            sql.replace("{item_id}", "%s"),
            (item_id, *params),
        )


def _as_uuid(value: str | UUID) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


def _item_state(repo: TextLabRepository, item_id: str | UUID) -> dict:
    with repo.db.connection() as connection:
        return dict(
            connection.execute(
                """
                SELECT status, attempts, error_code, available_at, finished_at,
                       EXTRACT(EPOCH FROM (available_at - now())) AS available_in
                FROM analysis_items
                WHERE id = %s
                """,
                (item_id,),
            ).fetchone()
        )


def test_cleanup_expired_preserves_active_items_and_removes_expired_sessions(
    repo, registry
):
    model_version = registry.active_info.version
    valid_session = repo.resolve_session(None)
    expired_session = repo.resolve_session(None)

    old_succeeded_job, _ = _create_repo_job(
        repo, valid_session.session_id, ["旧成功记录"], model_version=model_version
    )
    old_succeeded = old_succeeded_job["items"][0]["id"]
    assert repo.claim_next_item(job_id=old_succeeded_job["id"])["id"] == old_succeeded
    assert repo.complete_item(
        item_id=old_succeeded,
        score=0.8,
        label="偏积极",
        pinyin="jiù",
        model_version=model_version,
    )
    _update_item(
        repo,
        old_succeeded,
        "UPDATE analysis_items SET created_at = now() - interval '31 days' WHERE id = {item_id}",
    )

    old_failed_job, _ = _create_repo_job(
        repo,
        valid_session.session_id,
        ["旧失败记录"],
        model_version=model_version,
        max_attempts=1,
    )
    old_failed = old_failed_job["items"][0]["id"]
    repo.claim_next_item(job_id=old_failed_job["id"])
    repo.fail_item(item_id=old_failed, error_code="TimeoutError", retryable=True)
    _update_item(
        repo,
        old_failed,
        "UPDATE analysis_items SET created_at = now() - interval '31 days' WHERE id = {item_id}",
    )

    old_canceled_job, _ = _create_repo_job(
        repo, valid_session.session_id, ["旧取消记录"], model_version=model_version
    )
    old_canceled = old_canceled_job["items"][0]["id"]
    repo.cancel_job(valid_session.session_id, old_canceled_job["id"])
    _update_item(
        repo,
        old_canceled,
        "UPDATE analysis_items SET created_at = now() - interval '31 days' WHERE id = {item_id}",
    )

    old_queued_job, _ = _create_repo_job(
        repo, valid_session.session_id, ["旧排队记录"], model_version=model_version
    )
    old_queued = old_queued_job["items"][0]["id"]
    _update_item(
        repo,
        old_queued,
        "UPDATE analysis_items SET created_at = now() - interval '31 days' WHERE id = {item_id}",
    )

    old_processing_job, _ = _create_repo_job(
        repo, valid_session.session_id, ["旧处理中记录"], model_version=model_version
    )
    old_processing = repo.claim_next_item(job_id=old_processing_job["id"])["id"]
    _update_item(
        repo,
        old_processing,
        "UPDATE analysis_items SET created_at = now() - interval '31 days' WHERE id = {item_id}",
    )

    recent_job, _ = _create_repo_job(
        repo, valid_session.session_id, ["最近成功记录"], model_version=model_version
    )
    recent = recent_job["items"][0]["id"]
    repo.claim_next_item(job_id=recent_job["id"])
    repo.complete_item(
        item_id=recent,
        score=0.7,
        label="偏积极",
        pinyin="zuì jìn",
        model_version=model_version,
    )
    _update_item(
        repo,
        recent,
        "UPDATE analysis_items SET created_at = now() - interval '29 days' WHERE id = {item_id}",
    )

    expired_job, _ = _create_repo_job(
        repo, expired_session.session_id, ["过期会话记录"], model_version=model_version
    )
    expired_item = expired_job["items"][0]["id"]
    with repo.db.transaction() as connection:
        connection.execute(
            "UPDATE sessions SET expires_at = now() - interval '1 day' WHERE id = %s",
            (expired_session.session_id,),
        )

    result = repo.cleanup_expired(history_ttl_days=30)
    assert result["sessions"] >= 1

    with repo.db.connection() as connection:
        by_id = {
            row["id"]: row
            for row in connection.execute(
                """
                SELECT id, status
                FROM analysis_items
                WHERE id = ANY(%s)
                """,
                (
                    [
                        _as_uuid(old_succeeded),
                        _as_uuid(old_failed),
                        _as_uuid(old_canceled),
                        _as_uuid(old_queued),
                        _as_uuid(old_processing),
                        _as_uuid(recent),
                        _as_uuid(expired_item),
                    ],
                ),
            ).fetchall()
        }
        session_exists = connection.execute(
            "SELECT 1 FROM sessions WHERE id = %s",
            (valid_session.session_id,),
        ).fetchone()
        expired_exists = connection.execute(
            "SELECT 1 FROM sessions WHERE id = %s",
            (expired_session.session_id,),
        ).fetchone()

    assert old_succeeded not in by_id
    assert old_failed not in by_id
    assert old_canceled not in by_id
    assert expired_item not in by_id
    assert by_id[old_queued]["status"] == "queued"
    assert by_id[old_processing]["status"] == "processing"
    assert by_id[recent]["status"] == "succeeded"
    assert session_exists
    assert expired_exists is None
    assert repo.get_job(valid_session.session_id, old_queued_job["id"])["status"] == "queued"
    assert repo.get_job(valid_session.session_id, old_processing_job["id"])["status"] == "running"


def test_date_range_boundaries_are_utc_half_open(repo, settings, registry):
    texts = ["前一天末尾", "当天起点", "当天末尾", "次日零点"]
    timestamps = [
        "2026-01-09T23:59:59.999999+00:00",
        "2026-01-10T00:00:00+00:00",
        "2026-01-10T23:59:59.999999+00:00",
        "2026-01-11T00:00:00+00:00",
    ]
    item_ids: list[str] = []
    with _client(repo, settings, registry) as client:
        worker = Worker(repo, registry, settings)
        for text in texts:
            created = client.post(
                "/api/jobs",
                json={
                    "idempotency_key": uuid4().hex,
                    "items": [{"text": text}],
                },
            )
            assert created.status_code == 202
            job = created.json()
            assert worker.run_once(job_id=job["id"]).succeeded
            item_ids.append(job["items"][0]["id"])

        with repo.db.transaction() as connection:
            for item_id, timestamp in zip(item_ids, timestamps, strict=True):
                connection.execute(
                    "UPDATE analysis_items SET created_at = %s WHERE id = %s",
                    (datetime.fromisoformat(timestamp), UUID(item_id)),
                )

        history = client.get(
            "/api/history",
            params={"from": "2026-01-10", "to": "2026-01-10", "limit": 20},
        )
        assert history.status_code == 200
        assert [item["text"] for item in history.json()["items"]] == [
            "当天末尾",
            "当天起点",
        ]

        dashboard = client.get(
            "/api/dashboard",
            params={"from": "2026-01-10", "to": "2026-01-10"},
        )
        assert dashboard.status_code == 200
        body = dashboard.json()
        assert body["total"] == 2
        assert body["trend"] == [
            {
                "day": "2026-01-10",
                "count": 2,
                "positive": 2,
                "neutral": 0,
                "negative": 0,
            }
        ]

        invalid = client.get(
            "/api/history",
            params={"from": "2026-01-11", "to": "2026-01-10"},
        )
        assert invalid.status_code == 422


def test_retry_backoff_is_exponential_and_blocks_early_claim(repo, registry):
    session = repo.resolve_session(None)
    job, _ = _create_repo_job(
        repo,
        session.session_id,
        ["退避测试"],
        model_version=registry.active_info.version,
        max_attempts=3,
    )
    job_id = job["id"]
    item_id = job["items"][0]["id"]

    first = repo.claim_next_item(job_id=job_id)
    assert first and first["attempts"] == 1
    assert repo.fail_item(item_id=item_id, error_code="TimeoutError", retryable=True)
    state = _item_state(repo, item_id)
    assert state["status"] == "queued"
    assert state["attempts"] == 1
    assert state["error_code"] == "TimeoutError"
    assert 1.5 <= float(state["available_in"]) <= 3.0
    assert repo.claim_next_item(job_id=job_id) is None

    _update_item(
        repo,
        item_id,
        "UPDATE analysis_items SET available_at = now() - interval '1 second' WHERE id = {item_id}",
    )
    second = repo.claim_next_item(job_id=job_id)
    assert second and second["attempts"] == 2
    assert repo.fail_item(item_id=item_id, error_code="TimeoutError", retryable=True)
    state = _item_state(repo, item_id)
    assert state["status"] == "queued"
    assert state["attempts"] == 2
    assert 3.5 <= float(state["available_in"]) <= 5.0
    assert repo.claim_next_item(job_id=job_id) is None

    _update_item(
        repo,
        item_id,
        "UPDATE analysis_items SET available_at = now() - interval '1 second' WHERE id = {item_id}",
    )
    third = repo.claim_next_item(job_id=job_id)
    assert third and third["attempts"] == 3
    assert repo.fail_item(item_id=item_id, error_code="TimeoutError", retryable=True)
    terminal = _item_state(repo, item_id)
    assert terminal["status"] == "failed"
    assert terminal["attempts"] == 3
    assert terminal["finished_at"] is not None
    assert repo.get_job(session.session_id, job_id)["status"] == "failed"


class SlowFixedModel(FixedModel):
    def predict(self, text: str) -> ModelPrediction:
        time.sleep(0.002)
        return super().predict(text)


def test_multiple_workers_claim_each_item_exactly_once(
    test_database_url, settings
):
    item_count = 40
    worker_count = 4
    main_db = Database(test_database_url, min_size=1, max_size=2)
    main_db.open()
    main_repo = TextLabRepository(main_db)
    try:
        active = main_repo.get_active_model()
        assert active
        session = main_repo.resolve_session(None)
        job, _ = _create_repo_job(
            main_repo,
            session.session_id,
            [f"并发测试第 {index} 条" for index in range(item_count)],
            model_version=active["version"],
            max_attempts=2,
        )
        job_id = job["id"]
    finally:
        main_db.close()

    barrier = threading.Barrier(worker_count)
    outcomes = []
    errors = []
    lock = threading.Lock()

    def run_worker() -> None:
        local_db = Database(test_database_url, min_size=1, max_size=2)
        local_db.open()
        try:
            local_repo = TextLabRepository(local_db)
            local_settings = settings.with_overrides(
                worker_poll_seconds=0.005,
                worker_max_attempts=2,
            )
            local_registry = ModelRegistry(
                local_repo,
                local_settings,
                factory=lambda info, _path: SlowFixedModel(info),
            )
            local_registry.load()
            worker = Worker(local_repo, local_registry, local_settings)
            barrier.wait(timeout=5)
            while True:
                outcome = worker.run_once(job_id=job_id)
                if outcome.claimed:
                    with lock:
                        outcomes.append(outcome)
                    continue
                detail = local_repo.get_job(session.session_id, job_id)
                if detail["status"] in {"succeeded", "partial", "failed", "canceled"}:
                    break
                time.sleep(0.005)
        except Exception as exc:  # pragma: no cover - surfaced in assertion below
            with lock:
                errors.append(exc)
        finally:
            local_db.close()

    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        futures = [pool.submit(run_worker) for _ in range(worker_count)]
        for future in futures:
            future.result(timeout=30)

    assert not errors
    assert len(outcomes) == item_count
    assert len({outcome.item_id for outcome in outcomes}) == item_count
    assert all(outcome.succeeded for outcome in outcomes)

    verify_db = Database(test_database_url, min_size=1, max_size=2)
    verify_db.open()
    try:
        verify_repo = TextLabRepository(verify_db)
        detail = verify_repo.get_job(session.session_id, job_id)
        assert detail["status"] == "succeeded"
        assert detail["succeeded_items"] == item_count
        assert detail["failed_items"] == 0
        with verify_db.connection() as connection:
            attempts = connection.execute(
                """
                SELECT MIN(attempts) AS minimum, MAX(attempts) AS maximum
                FROM analysis_items
                WHERE job_id = %s
                """,
                (job_id,),
            ).fetchone()
        assert attempts["minimum"] == 1
        assert attempts["maximum"] == 1
    finally:
        verify_db.close()


def test_metrics_endpoint_gauges_and_access_boundary(repo, settings, registry):
    with _client(repo, settings, registry) as client:
        assert client.get("/api/health/live").status_code == 200
        response = client.get("/metrics")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/plain")
        body = response.text
        assert (
            'textlab_http_requests_total{method="GET",route="/api/health/live",status="200"} 1'
            in body
        )
        assert 'textlab_http_request_duration_seconds_bucket' in body
        assert "# TYPE textlab_queue_items gauge" in body
        for status in ("queued", "processing", "succeeded", "failed", "canceled"):
            assert f'textlab_queue_items{{status="{status}"}}' in body
        assert "textlab_database_up 1" in body
        assert (
            'textlab_active_model_info{version="char-linear-multidomain-v1",backend="char_linear"} 1'
            in body
        )

        hidden = client.get(
            "/metrics",
            headers={"X-Forwarded-For": "203.0.113.10"},
        )
        assert hidden.status_code == 404

    token_settings = settings.with_overrides(metrics_token="test-metrics-token")
    with _client(repo, token_settings, registry) as client:
        assert client.get("/metrics").status_code == 404
        assert (
            client.get(
                "/metrics",
                headers={"Authorization": "Bearer wrong"},
            ).status_code
            == 404
        )
        allowed = client.get(
            "/metrics",
            headers={"Authorization": "Bearer test-metrics-token"},
        )
        assert allowed.status_code == 200


def test_metrics_render_escapes_labels_and_reports_db_failure():
    metrics = RequestMetrics()
    metrics.observe_request("get", 'bad"route\\path', 200, 0.02)
    rendered = metrics.render(None, database_ok=False)
    assert 'route="bad\\"route\\\\path"' in rendered
    assert "textlab_database_up 0" in rendered
    assert 'textlab_queue_items{status="queued"} 0' in rendered
