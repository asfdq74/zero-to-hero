from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from .db import Database
from .sessions import SessionContext, hash_token, new_session_token, utcnow

TERMINAL_JOB_STATUSES = {"succeeded", "partial", "failed"}


class InvalidCursorError(ValueError):
    pass


def encode_cursor(created_at: datetime, item_id: UUID) -> str:
    payload = json.dumps(
        [created_at.astimezone(timezone.utc).isoformat(), str(item_id)],
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        created_at_text, item_id_text = json.loads(raw.decode("utf-8"))
        created_at = datetime.fromisoformat(created_at_text)
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        return created_at, UUID(item_id_text)
    except Exception as exc:
        raise InvalidCursorError("invalid cursor") from exc


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _normalize_pii(value) -> dict[str, int]:
    if isinstance(value, dict):
        return {str(key): int(count) for key, count in value.items()}
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, dict):
                return {str(key): int(count) for key, count in parsed.items()}
        except json.JSONDecodeError:
            pass
    return {}


def _item_from_row(row: dict) -> dict:
    return {
        "id": row["id"],
        "position": int(row["position"]),
        "client_ref": row.get("client_ref"),
        "status": row["status"],
        "text": row["text_redacted"],
        "pii_summary": _normalize_pii(row.get("pii_summary")),
        "redaction_policy": row["redaction_policy"],
        "source_length": int(row["source_length"]),
        "score": float(row["score"]) if row.get("score") is not None else None,
        "label": row.get("label"),
        "pinyin": row.get("pinyin"),
        "model_version": row.get("model_version"),
        "error_code": row.get("error_code"),
        "attempts": int(row["attempts"]),
        "created_at": row["created_at"],
        "finished_at": row.get("finished_at"),
    }


def _job_summary_from_row(row: dict) -> dict:
    return {
        "id": row["id"],
        "status": row["status"],
        "total_items": int(row["total_items"]),
        "queued_items": int(row["queued_items"]),
        "processing_items": int(row["processing_items"]),
        "succeeded_items": int(row["succeeded_items"]),
        "failed_items": int(row["failed_items"]),
        "canceled_items": int(row["canceled_items"]),
        "created_at": row["created_at"],
        "started_at": row.get("started_at"),
        "finished_at": row.get("finished_at"),
    }


_JOB_SELECT = """
SELECT
    j.id,
    j.status,
    j.created_at,
    j.started_at,
    j.finished_at,
    COUNT(i.id)::int AS total_items,
    COUNT(*) FILTER (WHERE i.status = 'queued')::int AS queued_items,
    COUNT(*) FILTER (WHERE i.status = 'processing')::int AS processing_items,
    COUNT(*) FILTER (WHERE i.status = 'succeeded')::int AS succeeded_items,
    COUNT(*) FILTER (WHERE i.status = 'failed')::int AS failed_items,
    COUNT(*) FILTER (WHERE i.status = 'canceled')::int AS canceled_items
FROM analysis_jobs j
LEFT JOIN analysis_items i ON i.job_id = j.id
"""


class TextLabRepository:
    def __init__(self, database: Database) -> None:
        self.db = database

    def ping(self) -> bool:
        return self.db.ping()

    def resolve_session(
        self,
        raw_token: str | None,
        ttl_days: int = 30,
        *,
        reissue_cookie: bool = False,
    ) -> SessionContext:
        now = utcnow()
        if raw_token and len(raw_token) <= 128:
            with self.db.transaction() as connection:
                row = connection.execute(
                    """
                    SELECT id, last_seen_at, expires_at
                    FROM sessions
                    WHERE token_hash = %s AND expires_at > %s
                    FOR UPDATE
                    """,
                    (hash_token(raw_token), now),
                ).fetchone()
                if row:
                    if row["last_seen_at"] < now - timedelta(minutes=5):
                        connection.execute(
                            "UPDATE sessions SET last_seen_at = %s WHERE id = %s",
                            (now, row["id"]),
                        )
                    return SessionContext(
                        session_id=row["id"],
                        raw_token=raw_token if reissue_cookie else None,
                        expires_at=row["expires_at"],
                    )

        token = new_session_token()
        session_id = uuid4()
        expires_at = now + timedelta(days=ttl_days)
        with self.db.transaction() as connection:
            connection.execute(
                """
                INSERT INTO sessions (id, token_hash, created_at, last_seen_at, expires_at)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (session_id, hash_token(token), now, now, expires_at),
            )
        return SessionContext(
            session_id=session_id,
            raw_token=token,
            expires_at=expires_at,
        )

    def get_model_info(self, version: str) -> dict | None:
        with self.db.connection() as connection:
            row = connection.execute(
                """
                SELECT version, display_name, backend, artifact_sha256,
                       active, metrics, created_at
                FROM model_versions
                WHERE version = %s
                """,
                (version,),
            ).fetchone()
        return dict(row) if row else None

    def get_active_model(self) -> dict | None:
        with self.db.connection() as connection:
            row = connection.execute(
                """
                SELECT version, display_name, backend, artifact_sha256,
                       active, metrics, created_at
                FROM model_versions
                WHERE active = true
                ORDER BY created_at DESC
                LIMIT 1
                """
            ).fetchone()
        return dict(row) if row else None

    def _feedback_summary(
        self,
        connection,
        session_id: UUID,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
    ) -> tuple[int, int]:
        params: list[object] = [session_id]
        filters = ["i.session_id = %s", "i.status = 'succeeded'"]
        if start_at is not None:
            filters.append("i.created_at >= %s")
            params.append(start_at)
        if end_at is not None:
            filters.append("i.created_at < %s")
            params.append(end_at)
        where = " AND ".join(filters)
        row = connection.execute(
            f"""
            SELECT
                COUNT(*)::int AS total,
                COUNT(*) FILTER (WHERE f.is_correct)::int AS correct
            FROM feedback f
            JOIN analysis_items i ON i.id = f.item_id
            WHERE {where}
            """,
            params,
        ).fetchone()
        return int(row["correct"] or 0), int(row["total"] or 0)

    def list_models(self, session_id: UUID) -> dict:
        with self.db.connection() as connection:
            rows = connection.execute(
                """
                SELECT version, display_name, backend, artifact_sha256,
                       active, metrics, created_at
                FROM model_versions
                ORDER BY active DESC, created_at DESC, version
                """
            ).fetchall()
            correct, total = self._feedback_summary(connection, session_id)
        versions = [
            {
                "version": row["version"],
                "display_name": row["display_name"],
                "backend": row["backend"],
                "artifact_sha256": row["artifact_sha256"],
                "active": bool(row["active"]),
                "metrics": row["metrics"] or {},
                "created_at": row["created_at"],
            }
            for row in rows
        ]
        active = next((row["version"] for row in versions if row["active"]), "snownlp")
        return {
            "active_version": active,
            "versions": versions,
            "feedback_correct": correct,
            "feedback_total": total,
        }

    def create_job(
        self,
        *,
        session_id: UUID,
        idempotency_key: str,
        items: list[dict],
        max_attempts: int = 3,
    ) -> tuple[dict, bool]:
        created = False
        with self.db.transaction() as connection:
            job_row = connection.execute(
                """
                INSERT INTO analysis_jobs (
                    id, session_id, idempotency_key, status, created_at
                )
                VALUES (%s, %s, %s, 'queued', now())
                ON CONFLICT (session_id, idempotency_key) DO NOTHING
                RETURNING id
                """,
                (uuid4(), session_id, idempotency_key),
            ).fetchone()
            if job_row:
                created = True
                job_id = job_row["id"]
                for position, item in enumerate(items):
                    connection.execute(
                        """
                        INSERT INTO analysis_items (
                            id, job_id, session_id, position, client_ref,
                            text_redacted, pii_summary, redaction_policy,
                            source_length, status, attempts, max_attempts,
                            available_at, model_version, created_at
                        )
                        VALUES (
                            %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, 'queued', 0, %s,
                            now(), %s, now()
                        )
                        """,
                        (
                            uuid4(),
                            job_id,
                            session_id,
                            position,
                            item.get("client_ref"),
                            item["text"],
                            Jsonb(item["pii_summary"]),
                            item["redaction_policy"],
                            int(item["source_length"]),
                            max_attempts,
                            item["model_version"],
                        ),
                    )
            else:
                existing = connection.execute(
                    """
                    SELECT id FROM analysis_jobs
                    WHERE session_id = %s AND idempotency_key = %s
                    """,
                    (session_id, idempotency_key),
                ).fetchone()
                job_id = existing["id"]
            detail = self._fetch_job(connection, session_id, job_id)
        return detail, created

    def _fetch_job(self, connection, session_id: UUID, job_id: UUID) -> dict | None:
        row = connection.execute(
            _JOB_SELECT
            + """
            WHERE j.id = %s AND j.session_id = %s
            GROUP BY j.id
            """,
            (job_id, session_id),
        ).fetchone()
        if not row:
            return None
        item_rows = connection.execute(
            """
            SELECT id, position, client_ref, status, text_redacted, pii_summary,
                   redaction_policy, source_length, score, label, pinyin,
                   model_version, error_code, attempts, created_at, finished_at
            FROM analysis_items
            WHERE job_id = %s AND session_id = %s
            ORDER BY position, id
            """,
            (job_id, session_id),
        ).fetchall()
        result = _job_summary_from_row(row)
        result["items"] = [_item_from_row(item) for item in item_rows]
        return result

    def get_job(self, session_id: UUID, job_id: UUID) -> dict | None:
        with self.db.connection() as connection:
            return self._fetch_job(connection, session_id, job_id)

    def list_jobs(self, session_id: UUID, limit: int = 20) -> list[dict]:
        with self.db.connection() as connection:
            rows = connection.execute(
                _JOB_SELECT
                + """
                WHERE j.session_id = %s
                GROUP BY j.id
                ORDER BY j.created_at DESC
                LIMIT %s
                """,
                (session_id, limit),
            ).fetchall()
        return [_job_summary_from_row(row) for row in rows]

    def cancel_job(self, session_id: UUID, job_id: UUID) -> dict | None:
        with self.db.transaction() as connection:
            row = connection.execute(
                """
                SELECT status FROM analysis_jobs
                WHERE id = %s AND session_id = %s
                """,
                (job_id, session_id),
            ).fetchone()
            if not row:
                return None
            if row["status"] not in TERMINAL_JOB_STATUSES and row["status"] != "canceled":
                connection.execute(
                    """
                    UPDATE analysis_items
                    SET status = 'canceled',
                        finished_at = now(),
                        locked_at = NULL,
                        lease_expires_at = NULL
                    WHERE job_id = %s AND status IN ('queued', 'processing')
                    """,
                    (job_id,),
                )
                connection.execute(
                    """
                    UPDATE analysis_jobs
                    SET status = 'canceled',
                        canceled_at = now(),
                        finished_at = now()
                    WHERE id = %s
                      AND status NOT IN ('succeeded', 'partial', 'failed', 'canceled')
                    """,
                    (job_id,),
                )
            detail = self._fetch_job(connection, session_id, job_id)
        return detail

    def retry_job(self, session_id: UUID, job_id: UUID) -> dict | None:
        with self.db.transaction() as connection:
            row = connection.execute(
                """
                SELECT id FROM analysis_jobs
                WHERE id = %s AND session_id = %s
                FOR UPDATE
                """,
                (job_id, session_id),
            ).fetchone()
            if not row:
                return None
            updated = connection.execute(
                """
                UPDATE analysis_items
                SET status = 'queued',
                    attempts = 0,
                    available_at = now(),
                    error_code = NULL,
                    finished_at = NULL,
                    locked_at = NULL,
                    lease_expires_at = NULL
                WHERE job_id = %s AND status = 'failed'
                RETURNING id
                """,
                (job_id,),
            ).fetchall()
            if updated:
                connection.execute(
                    """
                    UPDATE analysis_jobs
                    SET canceled_at = NULL,
                        finished_at = NULL
                    WHERE id = %s
                    """,
                    (job_id,),
                )
                self._recalculate_job_status(connection, job_id)
            detail = self._fetch_job(connection, session_id, job_id)
        return detail

    def _recalculate_job_status(self, connection, job_id: UUID) -> None:
        # Serialize per-job recomputation so concurrent item completions cannot
        # overwrite a newer terminal state with a stale "running" snapshot.
        locked = connection.execute(
            "SELECT status FROM analysis_jobs WHERE id = %s FOR UPDATE",
            (job_id,),
        ).fetchone()
        if not locked or locked["status"] == "canceled":
            return
        row = connection.execute(
            """
            SELECT
                COUNT(i.id)::int AS total,
                COUNT(*) FILTER (WHERE i.status = 'queued')::int AS queued,
                COUNT(*) FILTER (WHERE i.status = 'processing')::int AS processing,
                COUNT(*) FILTER (WHERE i.status = 'succeeded')::int AS succeeded,
                COUNT(*) FILTER (WHERE i.status = 'failed')::int AS failed,
                COUNT(*) FILTER (WHERE i.status = 'canceled')::int AS canceled
            FROM analysis_jobs j
            LEFT JOIN analysis_items i ON i.job_id = j.id
            WHERE j.id = %s
            GROUP BY j.id
            """,
            (job_id,),
        ).fetchone()
        if not row:
            return
        total = int(row["total"])
        queued = int(row["queued"])
        processing = int(row["processing"])
        succeeded = int(row["succeeded"])
        failed = int(row["failed"])
        if total == 0:
            status = "failed"
        elif succeeded == total:
            status = "succeeded"
        elif failed == total:
            status = "failed"
        elif failed > 0 and queued == 0 and processing == 0:
            status = "partial"
        elif queued == total:
            status = "queued"
        else:
            status = "running"
        terminal = status in TERMINAL_JOB_STATUSES
        connection.execute(
            """
            UPDATE analysis_jobs
            SET status = %s,
                finished_at = CASE
                    WHEN %s THEN COALESCE(finished_at, now())
                    ELSE NULL
                END
            WHERE id = %s
            """,
            (status, terminal, job_id),
        )

    def claim_next_item(
        self,
        *,
        lease_seconds: int = 120,
        job_id: UUID | None = None,
    ) -> dict | None:
        with self.db.transaction() as connection:
            expired_failed = connection.execute(
                """
                UPDATE analysis_items
                SET status = 'failed',
                    finished_at = now(),
                    error_code = 'lease_expired',
                    locked_at = NULL,
                    lease_expires_at = NULL
                WHERE status = 'processing'
                  AND lease_expires_at < now()
                  AND attempts >= max_attempts
                RETURNING job_id
                """
            ).fetchall()
            expired_requeued = connection.execute(
                """
                UPDATE analysis_items
                SET status = 'queued',
                    available_at = now(),
                    error_code = 'lease_expired',
                    locked_at = NULL,
                    lease_expires_at = NULL
                WHERE status = 'processing'
                  AND lease_expires_at < now()
                  AND attempts < max_attempts
                RETURNING job_id
                """
            ).fetchall()
            affected_jobs = {
                row["job_id"]
                for row in [*expired_failed, *expired_requeued]
                if row.get("job_id")
            }
            for affected_job_id in affected_jobs:
                self._recalculate_job_status(connection, affected_job_id)

            params: list[object] = []
            job_filter = ""
            if job_id is not None:
                job_filter = " AND i.job_id = %s"
                params.append(job_id)
            row = connection.execute(
                f"""
                SELECT i.id, i.job_id, i.session_id, i.text_redacted,
                       i.model_version, i.attempts, i.max_attempts
                FROM analysis_items i
                JOIN analysis_jobs j ON j.id = i.job_id
                WHERE i.status = 'queued'
                  AND i.available_at <= now()
                  AND j.status IN ('queued', 'running')
                  {job_filter}
                ORDER BY i.available_at, i.created_at, i.id
                FOR UPDATE OF i SKIP LOCKED
                LIMIT 1
                """,
                params,
            ).fetchone()
            if not row:
                return None
            claimed = connection.execute(
                """
                UPDATE analysis_items
                SET status = 'processing',
                    attempts = attempts + 1,
                    locked_at = now(),
                    lease_expires_at = now() + make_interval(secs => %s),
                    error_code = NULL,
                    started_at = COALESCE(started_at, now())
                WHERE id = %s
                RETURNING id, job_id, session_id, text_redacted,
                          model_version, attempts, max_attempts
                """,
                (lease_seconds, row["id"]),
            ).fetchone()
            connection.execute(
                """
                UPDATE analysis_jobs
                SET status = 'running',
                    started_at = COALESCE(started_at, now())
                WHERE id = %s AND status IN ('queued', 'running')
                """,
                (claimed["job_id"],),
            )
        return dict(claimed)

    def complete_item(
        self,
        *,
        item_id: UUID,
        score: float,
        label: str,
        pinyin: str,
        model_version: str,
    ) -> bool:
        with self.db.transaction() as connection:
            row = connection.execute(
                """
                UPDATE analysis_items
                SET status = 'succeeded',
                    score = %s,
                    label = %s,
                    pinyin = %s,
                    model_version = %s,
                    error_code = NULL,
                    finished_at = now(),
                    locked_at = NULL,
                    lease_expires_at = NULL
                WHERE id = %s AND status = 'processing'
                RETURNING job_id
                """,
                (score, label, pinyin, model_version, item_id),
            ).fetchone()
            if not row:
                return False
            if row.get("job_id"):
                self._recalculate_job_status(connection, row["job_id"])
        return True

    def fail_item(
        self,
        *,
        item_id: UUID,
        error_code: str,
        retryable: bool = True,
    ) -> bool:
        safe_code = "".join(
            char if char.isalnum() or char in "_.-" else "_"
            for char in error_code
        )[:64] or "worker_error"
        with self.db.transaction() as connection:
            row = connection.execute(
                """
                SELECT job_id, attempts, max_attempts, status
                FROM analysis_items
                WHERE id = %s
                FOR UPDATE
                """,
                (item_id,),
            ).fetchone()
            if not row or row["status"] != "processing":
                return False
            should_retry = retryable and int(row["attempts"]) < int(row["max_attempts"])
            if should_retry:
                delay_seconds = min(60, 2 ** int(row["attempts"]))
                connection.execute(
                    """
                    UPDATE analysis_items
                    SET status = 'queued',
                        available_at = now() + make_interval(secs => %s),
                        error_code = %s,
                        locked_at = NULL,
                        lease_expires_at = NULL
                    WHERE id = %s
                    """,
                    (delay_seconds, safe_code, item_id),
                )
            else:
                connection.execute(
                    """
                    UPDATE analysis_items
                    SET status = 'failed',
                        error_code = %s,
                        finished_at = now(),
                        locked_at = NULL,
                        lease_expires_at = NULL
                    WHERE id = %s
                    """,
                    (safe_code, item_id),
                )
            if row.get("job_id"):
                self._recalculate_job_status(connection, row["job_id"])
        return True

    def list_history(
        self,
        *,
        session_id: UUID,
        cursor: str | None = None,
        limit: int = 20,
        label: str | None = None,
        query: str | None = None,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
    ) -> tuple[list[dict], str | None]:
        params: list[object] = [session_id]
        filters = ["session_id = %s", "status = 'succeeded'"]
        if label:
            filters.append("label = %s")
            params.append(label)
        if query:
            filters.append("text_redacted ILIKE %s ESCAPE '\\'")
            params.append(f"%{_escape_like(query)}%")
        if start_at is not None:
            filters.append("created_at >= %s")
            params.append(start_at)
        if end_at is not None:
            filters.append("created_at < %s")
            params.append(end_at)
        if cursor:
            created_at, item_id = decode_cursor(cursor)
            filters.append("(created_at, id) < (%s, %s)")
            params.extend([created_at, item_id])
        params.append(limit + 1)
        sql = f"""
            SELECT id, position, client_ref, status, text_redacted, pii_summary,
                   redaction_policy, source_length, score, label, pinyin,
                   model_version, error_code, attempts, created_at, finished_at
            FROM analysis_items
            WHERE {' AND '.join(filters)}
            ORDER BY created_at DESC, id DESC
            LIMIT %s
        """
        with self.db.connection() as connection:
            rows = connection.execute(sql, params).fetchall()
        has_more = len(rows) > limit
        visible = rows[:limit]
        next_cursor = None
        if has_more and visible:
            next_cursor = encode_cursor(visible[-1]["created_at"], visible[-1]["id"])
        return [_item_from_row(row) for row in visible], next_cursor

    def _delete_job_if_empty(self, connection, job_id: UUID | None) -> None:
        if not job_id:
            return
        connection.execute(
            """
            DELETE FROM analysis_jobs j
            WHERE j.id = %s
              AND NOT EXISTS (
                  SELECT 1 FROM analysis_items i WHERE i.job_id = j.id
              )
            """,
            (job_id,),
        )

    def delete_history_item(self, session_id: UUID, item_id: UUID) -> bool:
        with self.db.transaction() as connection:
            row = connection.execute(
                """
                DELETE FROM analysis_items
                WHERE id = %s AND session_id = %s AND status = 'succeeded'
                RETURNING job_id
                """,
                (item_id, session_id),
            ).fetchone()
            if not row:
                return False
            if row.get("job_id"):
                self._recalculate_job_status(connection, row["job_id"])
                self._delete_job_if_empty(connection, row["job_id"])
        return True

    def clear_history(self, session_id: UUID) -> int:
        with self.db.transaction() as connection:
            rows = connection.execute(
                """
                DELETE FROM analysis_items
                WHERE session_id = %s AND status = 'succeeded'
                RETURNING job_id
                """,
                (session_id,),
            ).fetchall()
            for job_id in {row["job_id"] for row in rows if row.get("job_id")}:
                self._recalculate_job_status(connection, job_id)
                self._delete_job_if_empty(connection, job_id)
        return len(rows)

    def dashboard(
        self,
        *,
        session_id: UUID,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
    ) -> dict:
        params: list[object] = [session_id]
        filters = ["session_id = %s", "status = 'succeeded'"]
        if start_at is not None:
            filters.append("created_at >= %s")
            params.append(start_at)
        if end_at is not None:
            filters.append("created_at < %s")
            params.append(end_at)
        where = " AND ".join(filters)
        with self.db.connection() as connection:
            summary = connection.execute(
                f"""
                SELECT
                    COUNT(*)::int AS total,
                    COUNT(*) FILTER (WHERE label = '偏积极')::int AS positive,
                    COUNT(*) FILTER (WHERE label = '中性')::int AS neutral,
                    COUNT(*) FILTER (WHERE label = '偏消极')::int AS negative
                FROM analysis_items
                WHERE {where}
                """,
                params,
            ).fetchone()
            trend_rows = connection.execute(
                f"""
                SELECT
                    to_char(date_trunc('day', created_at AT TIME ZONE 'UTC'), 'YYYY-MM-DD') AS day,
                    COUNT(*)::int AS count,
                    COUNT(*) FILTER (WHERE label = '偏积极')::int AS positive,
                    COUNT(*) FILTER (WHERE label = '中性')::int AS neutral,
                    COUNT(*) FILTER (WHERE label = '偏消极')::int AS negative
                FROM analysis_items
                WHERE {where}
                GROUP BY 1
                ORDER BY 1
                """,
                params,
            ).fetchall()
            representative_columns = """
                id, position, client_ref, status, text_redacted, pii_summary,
                redaction_policy, source_length, score, label, pinyin,
                model_version, error_code, attempts, created_at, finished_at
            """
            high_rows = connection.execute(
                f"""
                SELECT {representative_columns}
                FROM analysis_items
                WHERE {where}
                ORDER BY score DESC NULLS LAST, created_at DESC
                LIMIT 3
                """,
                params,
            ).fetchall()
            low_rows = connection.execute(
                f"""
                SELECT {representative_columns}
                FROM analysis_items
                WHERE {where}
                ORDER BY score ASC NULLS LAST, created_at DESC
                LIMIT 3
                """,
                params,
            ).fetchall()
            feedback_correct, feedback_total = self._feedback_summary(
                connection, session_id, start_at, end_at
            )
        return {
            "total": int(summary["total"]),
            "labels": {
                "positive": int(summary["positive"]),
                "neutral": int(summary["neutral"]),
                "negative": int(summary["negative"]),
            },
            "trend": [
                {
                    "day": row["day"],
                    "count": int(row["count"]),
                    "positive": int(row["positive"]),
                    "neutral": int(row["neutral"]),
                    "negative": int(row["negative"]),
                }
                for row in trend_rows
            ],
            "representative_high": [_item_from_row(row) for row in high_rows],
            "representative_low": [_item_from_row(row) for row in low_rows],
            "feedback_correct": feedback_correct,
            "feedback_total": feedback_total,
        }

    def save_feedback(
        self,
        *,
        session_id: UUID,
        item_id: UUID,
        is_correct: bool,
        corrected_label: str | None,
    ) -> dict | None:
        with self.db.transaction() as connection:
            item = connection.execute(
                """
                SELECT id FROM analysis_items
                WHERE id = %s AND session_id = %s AND status = 'succeeded'
                """,
                (item_id, session_id),
            ).fetchone()
            if not item:
                return None
            row = connection.execute(
                """
                INSERT INTO feedback (
                    item_id, session_id, is_correct, corrected_label,
                    created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, now(), now())
                ON CONFLICT (item_id, session_id) DO UPDATE
                SET is_correct = EXCLUDED.is_correct,
                    corrected_label = EXCLUDED.corrected_label,
                    updated_at = now()
                RETURNING item_id, is_correct, corrected_label, updated_at
                """,
                (item_id, session_id, is_correct, corrected_label),
            ).fetchone()
        return dict(row)

    def cleanup_expired(self, history_ttl_days: int = 30) -> dict[str, int]:
        with self.db.transaction() as connection:
            expired_sessions = connection.execute(
                "DELETE FROM sessions WHERE expires_at < now() RETURNING id"
            ).fetchall()
            old_items = connection.execute(
                """
                DELETE FROM analysis_items
                WHERE created_at < now() - make_interval(days => %s)
                  AND status IN ('succeeded', 'failed', 'canceled')
                RETURNING job_id
                """,
                (history_ttl_days,),
            ).fetchall()
            for job_id in {
                row["job_id"] for row in old_items if row.get("job_id")
            }:
                self._recalculate_job_status(connection, job_id)
            orphan_jobs = connection.execute(
                """
                DELETE FROM analysis_jobs j
                WHERE NOT EXISTS (
                    SELECT 1 FROM analysis_items i WHERE i.job_id = j.id
                )
                RETURNING id
                """
            ).fetchall()
        return {
            "sessions": len(expired_sessions),
            "items": len(old_items),
            "jobs": len(orphan_jobs),
        }

    def get_metrics_snapshot(self) -> dict[str, object]:
        """Return bounded-cardinality operational gauges for /metrics."""
        with self.db.connection() as connection:
            item_rows = connection.execute(
                """
                SELECT status, COUNT(*)::int AS count
                FROM analysis_items
                GROUP BY status
                """
            ).fetchall()
            job_rows = connection.execute(
                """
                SELECT status, COUNT(*)::int AS count
                FROM analysis_jobs
                GROUP BY status
                """
            ).fetchall()
            active_model = connection.execute(
                """
                SELECT version, backend
                FROM model_versions
                WHERE active = true
                ORDER BY created_at DESC
                LIMIT 1
                """
            ).fetchone()
        return {
            "items": {row["status"]: int(row["count"]) for row in item_rows},
            "jobs": {row["status"]: int(row["count"]) for row in job_rows},
            "active_model": dict(active_model) if active_model else None,
        }
