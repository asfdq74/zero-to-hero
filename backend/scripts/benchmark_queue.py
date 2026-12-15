from __future__ import annotations

import argparse
import json
import math
import os
import platform
import statistics
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from psycopg.conninfo import conninfo_to_dict

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from textlab.config import Settings
from textlab.db import Database
from textlab.models.registry import ModelRegistry
from textlab.redaction import redact_text
from textlab.repository import TextLabRepository
from textlab.worker import Worker

TERMINAL_JOB_STATUSES = {"succeeded", "partial", "failed", "canceled"}


def _percentile(values: list[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, math.ceil(quantile * len(ordered)) - 1)
    return round(ordered[max(0, index)], 3)


def _latency_summary(values: list[float]) -> dict[str, float]:
    if not values:
        return {"min": 0.0, "p50": 0.0, "p95": 0.0, "max": 0.0, "mean": 0.0}
    return {
        "min": round(min(values), 3),
        "p50": _percentile(values, 0.50),
        "p95": _percentile(values, 0.95),
        "max": round(max(values), 3),
        "mean": round(statistics.fmean(values), 3),
    }


def _load_texts(paths: list[Path]) -> list[str]:
    texts: list[str] = []
    for path in paths:
        for line_number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if not line.strip():
                continue
            row = json.loads(line)
            text = str(row.get("text", "")).strip()
            if not text:
                raise ValueError(f"empty text at {path}:{line_number}")
            texts.append(text)
    if not texts:
        raise ValueError("benchmark corpus is empty")
    return texts


def _validate_test_database(dsn: str) -> str:
    try:
        dbname = str(conninfo_to_dict(dsn).get("dbname", ""))
    except Exception as exc:
        raise ValueError("invalid --database-url") from exc
    normalized = dbname.lower()
    if "test" not in normalized and "benchmark" not in normalized:
        raise ValueError(
            "benchmark_queue only runs on databases whose name contains test or benchmark"
        )
    return dbname


def _build_items(
    corpus: list[str],
    total_items: int,
    model_version: str,
) -> list[dict[str, object]]:
    items: list[dict[str, object]] = []
    for index in range(total_items):
        raw_text = corpus[index % len(corpus)]
        redaction = redact_text(raw_text)
        items.append(
            {
                "client_ref": f"bench-{index:04d}",
                "text": redaction.text,
                "pii_summary": redaction.summary_payload(),
                "redaction_policy": redaction.policy_version,
                "source_length": len(raw_text),
                "model_version": model_version,
            }
        )
    return items


def run_benchmark(args: argparse.Namespace) -> dict:
    dbname = _validate_test_database(args.database_url)
    corpus_paths = [Path(path).resolve() for path in args.corpus]
    corpus = _load_texts(corpus_paths)
    settings = Settings(
        database_url=args.database_url,
        allowed_origins=(),
        cookie_secure=False,
        worker_inprocess=False,
        db_pool_min=1,
        db_pool_max=max(4, args.workers + 2),
        worker_poll_seconds=args.poll_interval_ms / 1000.0,
        worker_lease_seconds=max(30, args.lease_seconds),
        worker_maintenance_seconds=3600,
        worker_max_attempts=3,
    )

    main_db = Database(
        args.database_url,
        min_size=1,
        max_size=max(4, args.workers + 2),
    )
    main_db.open()
    try:
        main_repo = TextLabRepository(main_db)
        with main_db.connection() as connection:
            actual_dbname = connection.execute(
                "SELECT current_database() AS name"
            ).fetchone()["name"]
            normalized = str(actual_dbname).lower()
            if "test" not in normalized and "benchmark" not in normalized:
                raise RuntimeError("connected database is not a test/benchmark database")
            tables = connection.execute(
                """
                SELECT to_regclass('public.analysis_items') AS items,
                       to_regclass('public.analysis_jobs') AS jobs,
                       to_regclass('public.model_versions') AS models
                """
            ).fetchone()
            if not tables or not all(tables.values()):
                raise RuntimeError(
                    "database is not migrated; run `alembic upgrade head` on the test database first"
                )
            active_queue = connection.execute(
                """
                SELECT COUNT(*)::int AS count
                FROM analysis_items
                WHERE status IN ('queued', 'processing')
                """
            ).fetchone()["count"]
            if active_queue:
                raise RuntimeError(
                    "test database already contains queued/processing work; use a clean test database"
                )
            server_version = connection.execute(
                "SELECT current_setting('server_version') AS version"
            ).fetchone()["version"]

        registry = ModelRegistry(main_repo, settings)
        model_load_started = time.perf_counter()
        registry.load()
        model_load_ms = round((time.perf_counter() - model_load_started) * 1000, 3)
        model_info = registry.active_info
        artifact_path = settings.model_artifact_dir / f"{model_info.version}.json"
        artifact_bytes = artifact_path.stat().st_size if artifact_path.exists() else None

        session = main_repo.resolve_session(None)
        items = _build_items(corpus, args.items, model_info.version)
        job_ids = []
        submitted = 0
        started = time.perf_counter()
        while submitted < len(items):
            batch = items[submitted : submitted + args.batch_size]
            job, created = main_repo.create_job(
                session_id=session.session_id,
                idempotency_key=uuid4().hex,
                items=batch,
                max_attempts=3,
            )
            if not created:
                raise RuntimeError("benchmark idempotency key unexpectedly replayed")
            job_ids.append(job["id"])
            submitted += len(batch)

        barrier = threading.Barrier(args.workers)
        stop_event = threading.Event()
        outcomes: list[tuple[int, bool, str]] = []
        errors: list[tuple[int, str]] = []
        lock = threading.Lock()

        def worker_thread(worker_index: int) -> None:
            worker_db = Database(
                args.database_url,
                min_size=1,
                max_size=2,
            )
            worker_db.open()
            try:
                worker_repo = TextLabRepository(worker_db)
                worker_registry = ModelRegistry(worker_repo, settings)
                worker_registry.load()
                worker = Worker(worker_repo, worker_registry, settings)
                barrier.wait(timeout=10)
                while not stop_event.is_set():
                    outcome = worker.run_once()
                    if outcome.claimed:
                        with lock:
                            outcomes.append(
                                (worker_index, outcome.succeeded, str(outcome.item_id))
                            )
                        continue
                    with worker_db.connection() as connection:
                        active = connection.execute(
                            """
                            SELECT EXISTS (
                                SELECT 1
                                FROM analysis_jobs
                                WHERE id = ANY(%s)
                                  AND status IN ('queued', 'running')
                            ) AS active
                            """,
                            (job_ids,),
                        ).fetchone()["active"]
                    if not active:
                        break
                    stop_event.wait(args.poll_interval_ms / 1000.0)
            except Exception as exc:
                with lock:
                    errors.append((worker_index, type(exc).__name__))
                stop_event.set()
            finally:
                worker_db.close()

        threads = [
            threading.Thread(
                target=worker_thread,
                args=(index,),
                name=f"benchmark-worker-{index}",
            )
            for index in range(args.workers)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=args.timeout_seconds)
            if thread.is_alive():
                stop_event.set()
                raise RuntimeError("benchmark timed out waiting for worker threads")
        wall_seconds = time.perf_counter() - started
        if errors:
            raise RuntimeError(f"worker errors: {errors}")

        terminal_statuses = {"succeeded", "partial", "failed", "canceled"}
        with main_db.connection() as connection:
            job_rows = connection.execute(
                """
                SELECT j.id, j.status, COUNT(i.id)::int AS total_items,
                       COUNT(*) FILTER (WHERE i.status = 'succeeded')::int AS succeeded_items,
                       COUNT(*) FILTER (WHERE i.status = 'failed')::int AS failed_items,
                       MAX(i.attempts)::int AS max_attempts_used
                FROM analysis_jobs j
                LEFT JOIN analysis_items i ON i.job_id = j.id
                WHERE j.id = ANY(%s)
                GROUP BY j.id
                ORDER BY j.created_at, j.id
                """,
                (job_ids,),
            ).fetchall()
            timing_row = connection.execute(
                """
                SELECT
                    COALESCE(
                        AVG(EXTRACT(EPOCH FROM (j.finished_at - j.created_at)) * 1000),
                        0
                    ) AS avg_job_ms,
                    COALESCE(
                        PERCENTILE_CONT(0.5) WITHIN GROUP (
                            ORDER BY EXTRACT(EPOCH FROM (j.finished_at - j.created_at)) * 1000
                        ),
                        0
                    ) AS p50_job_ms,
                    COALESCE(
                        PERCENTILE_CONT(0.95) WITHIN GROUP (
                            ORDER BY EXTRACT(EPOCH FROM (j.finished_at - j.created_at)) * 1000
                        ),
                        0
                    ) AS p95_job_ms,
                    COALESCE(
                        MAX(EXTRACT(EPOCH FROM (j.finished_at - j.created_at)) * 1000),
                        0
                    ) AS max_job_ms
                FROM analysis_jobs j
                WHERE j.id = ANY(%s)
                  AND j.finished_at IS NOT NULL
                """,
                (job_ids,),
            ).fetchone()
            item_rows = connection.execute(
                """
                SELECT
                    EXTRACT(EPOCH FROM (started_at - created_at)) * 1000 AS queue_wait_ms,
                    EXTRACT(EPOCH FROM (finished_at - started_at)) * 1000 AS processing_ms
                FROM analysis_items
                WHERE job_id = ANY(%s)
                  AND status = 'succeeded'
                """,
                (job_ids,),
            ).fetchall()
            attempts = connection.execute(
                """
                SELECT MIN(attempts)::int AS minimum, MAX(attempts)::int AS maximum
                FROM analysis_items
                WHERE job_id = ANY(%s)
                """,
                (job_ids,),
            ).fetchone()
    finally:
        main_db.close()

    succeeded_items = sum(int(row["succeeded_items"]) for row in job_rows)
    failed_items = sum(int(row["failed_items"]) for row in job_rows)
    if any(row["status"] not in terminal_statuses for row in job_rows):
        raise RuntimeError("benchmark finished with non-terminal jobs")
    if succeeded_items != len(items) or failed_items:
        raise RuntimeError(
            f"benchmark correctness check failed: succeeded={succeeded_items}, failed={failed_items}"
        )
    if len({item_id for _, _, item_id in outcomes}) != len(items) or len(outcomes) < len(items):
        raise RuntimeError("worker outcomes did not cover every item")

    worker_counts = Counter(index for index, _, _ in outcomes)
    queue_waits = [float(row["queue_wait_ms"]) for row in item_rows]
    processing = [float(row["processing_ms"]) for row in item_rows]
    report = {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "environment": {
            "platform": platform.platform(),
            "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
            "python": platform.python_version(),
            "database_name": dbname,
            "postgresql_version": server_version,
        },
        "model": {
            "version": model_info.version,
            "backend": model_info.backend,
            "load_time_ms": model_load_ms,
            "artifact_bytes": artifact_bytes,
        },
        "config": {
            "total_items": args.items,
            "workers": args.workers,
            "batch_size": args.batch_size,
            "poll_interval_ms": args.poll_interval_ms,
            "corpus_files": [str(path) for path in corpus_paths],
            "corpus_unique_texts": len(set(corpus)),
            "corpus_mode": "cycled_fixed_smoke_texts",
        },
        "results": {
            "jobs_created": len(job_rows),
            "items_total": len(items),
            "items_succeeded": succeeded_items,
            "items_failed": failed_items,
            "success_rate": round(succeeded_items / len(items), 6),
            "claimed_attempts": len(outcomes),
            "retry_claims": len(outcomes) - len(items),
            "minimum_attempts_per_item": int(attempts["minimum"]),
            "maximum_attempts_per_item": int(attempts["maximum"]),
            "wall_time_seconds": round(wall_seconds, 6),
            "throughput_items_per_second": round(succeeded_items / wall_seconds, 3),
            "job_latency_ms": {
                "mean": round(float(timing_row["avg_job_ms"]), 3),
                "p50": round(float(timing_row["p50_job_ms"]), 3),
                "p95": round(float(timing_row["p95_job_ms"]), 3),
                "max": round(float(timing_row["max_job_ms"]), 3),
            },
            "item_queue_wait_ms": _latency_summary(queue_waits),
            "item_processing_ms": _latency_summary(processing),
            "items_by_worker": {
                str(index): int(worker_counts.get(index, 0))
                for index in range(args.workers)
            },
        },
        "jobs": [
            {
                "id": str(row["id"]),
                "status": row["status"],
                "total_items": int(row["total_items"]),
                "succeeded_items": int(row["succeeded_items"]),
                "failed_items": int(row["failed_items"]),
                "max_attempts_used": int(row["max_attempts_used"] or 0),
            }
            for row in job_rows
        ],
    }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Benchmark the PostgreSQL-backed TextLab queue on a test database"
    )
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--items", type=int, default=120)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--batch-size", type=int, default=20)
    parser.add_argument("--poll-interval-ms", type=int, default=5)
    parser.add_argument("--lease-seconds", type=int, default=60)
    parser.add_argument("--timeout-seconds", type=int, default=120)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--corpus",
        action="append",
        type=Path,
        default=None,
        help="JSONL corpus file(s); defaults to the 24 checked-in smoke texts",
    )
    args = parser.parse_args()
    if args.items < 1 or args.workers < 1 or args.batch_size < 1:
        parser.error("items, workers and batch-size must be positive")
    if args.corpus is None:
        args.corpus = [
            BACKEND_ROOT / "tests" / "data" / "train_smoke.jsonl",
            BACKEND_ROOT / "tests" / "data" / "test_smoke.jsonl",
        ]
    try:
        report = run_benchmark(args)
    except Exception as exc:
        parser.exit(1, f"benchmark failed: {exc}\n")
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized + "\n", encoding="utf-8")
    print(serialized)


if __name__ == "__main__":
    main()
