from __future__ import annotations

import json
from uuid import uuid4

from fastapi.testclient import TestClient

from conftest import FixedModel
from textlab.app import create_app
from textlab.models.registry import ModelRegistry
from textlab.worker import Worker


def _client(repo, settings, registry):
    app = create_app(settings=settings, repository=repo, registry=registry)
    return TestClient(app)


def _create_job(client, texts: list[str], key: str | None = None):
    return client.post(
        "/api/jobs",
        json={
            "idempotency_key": key or uuid4().hex,
            "items": [
                {"client_ref": f"row-{index}", "text": text}
                for index, text in enumerate(texts)
            ],
        },
    )


def test_health_profile_redaction_job_idempotency_and_export(
    repo, settings, registry
):
    with _client(repo, settings, registry) as client:
        assert client.get("/api/health/live").json() == {"status": "ok"}
        ready = client.get("/api/health/ready")
        assert ready.status_code == 200
        assert ready.json() == {
            "status": "ready",
            "database": True,
            "model": True,
        }
        profile = client.get("/api/profile").json()
        assert profile["heroTitle"] == "文字实验室"
        assert profile["capabilities"][0]["title"] == "规则脱敏"

        preview = client.post(
            "/api/redactions/preview",
            json={"text": "请联系 13800138000 或 user@example.com"},
        )
        assert preview.status_code == 200
        preview_body = preview.json()
        assert preview_body["masked_text"] == "请联系 [手机号#1] 或 [邮箱#1]"
        assert preview_body["pii_summary"] == {"phone": 1, "email": 1}
        assert client.cookies.get("textlab_session")

        key = uuid4().hex
        raw = "我很满意，电话 13800138000，邮箱 user@example.com"
        created = _create_job(client, [raw], key=key)
        assert created.status_code == 202
        body = created.json()
        job_id = body["id"]
        assert body["status"] == "queued"
        assert "13800138000" not in created.text
        assert body["items"][0]["text"] == "我很满意，电话 [手机号#1]，邮箱 [邮箱#1]"
        assert created.headers["x-idempotent-replayed"] == "false"

        replay = _create_job(client, [raw], key=key)
        assert replay.status_code == 202
        assert replay.json()["id"] == job_id
        assert replay.headers["x-idempotent-replayed"] == "true"
        assert len(replay.json()["items"]) == 1

        outcome = Worker(repo, registry, settings).run_once(job_id=job_id)
        assert outcome.claimed and outcome.succeeded
        detail = client.get(f"/api/jobs/{job_id}").json()
        assert detail["status"] == "succeeded"
        item = detail["items"][0]
        assert item["score"] == 0.88
        assert item["label"] == "偏积极"
        assert item["model_version"] == registry.active_info.version
        assert "[手机号#1]" in item["pinyin"]

        exported_csv = client.get(f"/api/jobs/{job_id}/export?format=csv")
        assert exported_csv.status_code == 200
        assert "text/csv" in exported_csv.headers["content-type"]
        assert "13800138000" not in exported_csv.text
        assert "[手机号#1]" in exported_csv.text
        exported_json = client.get(f"/api/jobs/{job_id}/export?format=json")
        assert exported_json.json()["items"][0]["id"] == item["id"]


def test_history_dashboard_feedback_and_cross_session_isolation(
    repo, settings, registry
):
    with _client(repo, settings, registry) as client:
        ws = Worker(repo, registry, settings)
        for text in ("今天很满意", "非常失望，体验糟糕", "服务还不错"):
            job = _create_job(client, [text]).json()
            assert ws.run_once(job_id=job["id"]).succeeded

        first = client.get("/api/history?limit=2").json()
        assert len(first["items"]) == 2
        assert first["next_cursor"]
        second = client.get(
            f"/api/history?limit=2&cursor={first['next_cursor']}"
        ).json()
        assert len(second["items"]) == 1
        assert {item["id"] for item in first["items"]}.isdisjoint(
            {item["id"] for item in second["items"]}
        )

        negative = client.get("/api/history?label=偏消极").json()
        assert len(negative["items"]) == 1
        assert negative["items"][0]["label"] == "偏消极"
        keyword = client.get("/api/history?q=服务").json()
        assert len(keyword["items"]) == 1
        assert "服务" in keyword["items"][0]["text"]

        dashboard = client.get("/api/dashboard").json()
        assert dashboard["total"] == 3
        assert dashboard["labels"] == {"positive": 2, "neutral": 0, "negative": 1}
        assert len(dashboard["representative_high"]) == 3
        assert dashboard["feedback_total"] == 0

        item_id = negative["items"][0]["id"]
        feedback = client.post(
            f"/api/analyses/{item_id}/feedback",
            json={"is_correct": False, "corrected_label": "中性"},
        )
        assert feedback.status_code == 200
        assert feedback.json()["corrected_label"] == "中性"
        models = client.get("/api/models").json()
        assert models["feedback_total"] == 1
        assert models["feedback_correct"] == 0

        with _client(repo, settings, registry) as other:
            assert other.get("/api/history").json()["items"] == []
            assert other.get(f"/api/jobs/{job['id']}").status_code == 404
            assert other.delete(f"/api/history/{item_id}").status_code == 404
            assert (
                other.post(
                    f"/api/analyses/{item_id}/feedback",
                    json={"is_correct": True},
                ).status_code
                == 404
            )

        assert client.delete(f"/api/history/{item_id}").status_code == 200
        assert client.get("/api/history").json()["items"].__len__() == 2
        cleared = client.delete("/api/history")
        assert cleared.json() == {"deleted_count": 2}
        assert client.get("/api/dashboard").json()["total"] == 0


def test_cancel_retry_and_lease_recovery(repo, settings, registry):
    with _client(repo, settings, registry) as client:
        canceled_job = _create_job(client, ["这条不会执行"]).json()
        canceled = client.post(f"/api/jobs/{canceled_job['id']}/cancel")
        assert canceled.status_code == 200
        assert canceled.json()["status"] == "canceled"
        assert (
            Worker(repo, registry, settings).run_once(job_id=canceled_job["id"]).claimed
            is False
        )

        retry_job = _create_job(client, ["先失败，再成功"]).json()
        failing_registry = ModelRegistry(
            repo,
            settings,
            factory=lambda info, _path: FixedModel(info, failing=True),
        )
        failing_registry.load()
        outcome = Worker(repo, failing_registry, settings).run_once(
            job_id=retry_job["id"]
        )
        assert outcome.claimed and not outcome.succeeded
        failed = client.get(f"/api/jobs/{retry_job['id']}").json()
        assert failed["status"] == "failed"
        assert failed["items"][0]["error_code"] == "RuntimeError"
        retried = client.post(f"/api/jobs/{retry_job['id']}/retry")
        assert retried.status_code == 200
        assert retried.json()["status"] == "queued"
        assert retried.json()["items"][0]["attempts"] == 0
        assert (
            Worker(repo, registry, settings)
            .run_once(job_id=retry_job["id"])
            .succeeded
        )

        session = repo.resolve_session(None)
        lease_job, _ = repo.create_job(
            session_id=session.session_id,
            idempotency_key=uuid4().hex,
            items=[
                {
                    "client_ref": None,
                    "text": "租约恢复测试",
                    "pii_summary": {},
                    "redaction_policy": "rules-v1",
                    "source_length": 6,
                    "model_version": registry.active_info.version,
                }
            ],
            max_attempts=3,
        )
        first_claim = repo.claim_next_item(
            lease_seconds=-1, job_id=lease_job["id"]
        )
        assert first_claim and first_claim["attempts"] == 1
        second_claim = repo.claim_next_item(
            lease_seconds=120, job_id=lease_job["id"]
        )
        assert second_claim["id"] == first_claim["id"]
        assert second_claim["attempts"] == 2


def test_validation_does_not_echo_raw_text(repo, settings, registry):
    canary = "SECRET_CANARY_" + "A" * 80
    with _client(repo, settings, registry) as client:
        response = _create_job(client, [canary * 20])
        assert response.status_code == 422
        assert canary not in response.text
        assert "SECRET_CANARY" not in response.text
        assert response.json()["code"] == "validation_error"


def test_csv_export_neutralizes_spreadsheet_formulas(repo, settings, registry):
    with _client(repo, settings, registry) as client:
        job = _create_job(client, ["=SUM(1,1) 测试公式"]).json()
        outcome = Worker(repo, registry, settings).run_once(job_id=job["id"])
        assert outcome.succeeded
        exported = client.get(f"/api/jobs/{job['id']}/export?format=csv")
        assert exported.status_code == 200
        assert "'=SUM(1,1) 测试公式" in exported.text
        assert "\n=SUM(1,1)" not in exported.text


def test_legacy_cookie_is_reissued_and_failure_logs_do_not_echo_text(
    repo, settings, registry, caplog
):
    from datetime import datetime, timedelta, timezone
    import logging
    from textlab.sessions import hash_token

    legacy_token = f"legacy-{uuid4()}-" + "x" * 32
    now = datetime.now(timezone.utc)
    with repo.db.transaction() as connection:
        connection.execute(
            """
            INSERT INTO sessions (id, token_hash, created_at, last_seen_at, expires_at)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                uuid4(),
                hash_token(legacy_token),
                now,
                now,
                now + timedelta(days=30),
            ),
        )

    canary = "LOG_CANARY_13800138000"
    with _client(repo, settings, registry) as client:
        response = client.get(
            "/api/history",
            headers={"Cookie": f"session_id={legacy_token}"},
        )
        assert response.status_code == 200
        assert response.cookies.get("textlab_session") == legacy_token

        job = _create_job(client, ["这条会触发失败日志"]).json()
        assert job["id"]

    failing_registry = ModelRegistry(
        repo,
        settings,
        factory=lambda info, _path: FixedModel(info, failing=True),
    )
    failing_registry.load()
    model = failing_registry.model_for()

    def leaky_predict(text):
        raise RuntimeError(canary)

    model.predict = leaky_predict  # type: ignore[method-assign]
    with caplog.at_level(logging.ERROR, logger="textlab.worker"):
        outcome = Worker(repo, failing_registry, settings).run_once(job_id=job["id"])
    assert outcome.claimed and not outcome.succeeded
    assert canary not in caplog.text


def test_migrated_default_model_loads_verified_ccsd_artifact(repo, settings):
    active = repo.get_active_model()
    assert active["version"] == "char-linear-multidomain-v1"
    assert active["backend"] == "char_linear"
    assert active["artifact_sha256"] == (
        "12ba48a1e5bb77dd146ae927fab2982137e3ef0187b0670e7ebe860899ceefa7"
    )
    assert active["metrics"]["macro_f1"] == 0.7649
    assert active["metrics"]["peak_rss_mb"] == 69.2
    baseline = repo.get_model_info("snownlp-0.12.3")
    assert baseline["metrics"]["macro_f1"] == 0.5518
    assert baseline["metrics"]["peak_rss_mb"] == 424.5
    previous = repo.get_model_info("char-nb-ccsd-v2")
    assert previous["active"] is False
    assert previous["metrics"]["macro_f1"] == 0.8647

    registry = ModelRegistry(repo, settings)
    registry.load()
    assert registry.ready
    prediction = registry.model_for().predict("服务很好，整体非常满意。")
    assert 0.0 <= prediction.score <= 1.0
    assert prediction.label in {"偏积极", "中性", "偏消极"}


def test_worker_does_not_send_placeholders_to_model(repo, settings):
    captured: list[str] = []

    class RecordingModel(FixedModel):
        def predict(self, text):
            captured.append(text)
            return super().predict(text)

    recording_registry = ModelRegistry(
        repo,
        settings,
        factory=lambda info, _path: RecordingModel(info),
    )
    recording_registry.load()

    with _client(repo, settings, recording_registry) as client:
        job = _create_job(client, ["联系13800138000，我对这次服务非常满意。"]).json()
        outcome = Worker(repo, recording_registry, settings).run_once(job_id=job["id"])
        assert outcome.succeeded

    assert captured == ["联系 ，我对这次服务非常满意。"]
