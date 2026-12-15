"""Initial TextLab v2 schema and legacy history migration.

Revision ID: 0001_textlab_v2
Revises:
Create Date: 2026-12-15
"""
from __future__ import annotations

import hashlib
import json
import uuid as uuid_module
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from alembic import op

from textlab.models.base import LABELS, label_for_score
from textlab.redaction import pinyin_for_redacted, redact_text

revision = "0001_textlab_v2"
down_revision = None
branch_labels = None
depends_on = None


def _parse_old_datetime(value: object) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            parsed = datetime.now(timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _migrate_legacy_history(bind) -> None:
    rows = bind.execute(
        sa.text(
            """
            SELECT id, session_id, text, score, label, pinyin, created_at
            FROM history
            ORDER BY id
            """
        )
    ).mappings().all()
    session_ids: dict[str, uuid_module.UUID] = {}
    positions: dict[uuid_module.UUID, int] = {}
    now = datetime.now(timezone.utc)
    for row in rows:
        raw_session = str(row["session_id"] or "")
        if raw_session in session_ids:
            session_uuid = session_ids[raw_session]
        else:
            try:
                session_uuid = uuid_module.UUID(raw_session)
            except (ValueError, AttributeError):
                session_uuid = uuid_module.uuid5(
                    uuid_module.NAMESPACE_URL, f"textlab-legacy:{raw_session}"
                )
            session_ids[raw_session] = session_uuid
            token_hash = hashlib.sha256(raw_session.encode("utf-8")).digest()
            bind.execute(
                sa.text(
                    """
                    INSERT INTO sessions (
                        id, token_hash, created_at, last_seen_at, expires_at
                    )
                    VALUES (
                        :id, :token_hash, now(), now(), now() + interval '30 days'
                    )
                    ON CONFLICT (id) DO NOTHING
                    """
                ),
                {"id": session_uuid, "token_hash": token_hash},
            )

        original_text = str(row["text"] or "").strip()
        if not original_text:
            original_text = "（旧版空记录）"
        redaction = redact_text(original_text)
        created_at = _parse_old_datetime(row["created_at"])
        try:
            score = max(0.0, min(1.0, float(row["score"])))
        except (TypeError, ValueError):
            score = 0.5
        label = row["label"]
        if label not in LABELS:
            label = label_for_score(score)
        position = positions.get(session_uuid, 0)
        positions[session_uuid] = position + 1
        bind.execute(
            sa.text(
                """
                INSERT INTO analysis_items (
                    id, job_id, session_id, position, client_ref,
                    text_redacted, pii_summary, redaction_policy,
                    source_length, status, attempts, max_attempts,
                    available_at, pinyin, score, label, model_version,
                    created_at, started_at, finished_at
                )
                VALUES (
                    :id, NULL, :session_id, :position, NULL,
                    :text_redacted, CAST(:pii_summary AS jsonb), :policy,
                    :source_length, 'succeeded', 1, 3,
                    :created_at, :pinyin, :score, :label, 'snownlp-0.12.3',
                    :created_at, :created_at, :created_at
                )
                """
            ),
            {
                "id": uuid_module.uuid4(),
                "session_id": session_uuid,
                "position": position,
                "text_redacted": redaction.text,
                "pii_summary": json.dumps(
                    redaction.summary_payload(), ensure_ascii=False
                ),
                "policy": redaction.policy_version,
                "source_length": len(original_text),
                "created_at": created_at,
                "pinyin": pinyin_for_redacted(redaction.text),
                "score": score,
                "label": label,
            },
        )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    has_legacy_history = inspector.has_table("history")

    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            id UUID PRIMARY KEY,
            token_hash BYTEA NOT NULL UNIQUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at TIMESTAMPTZ NOT NULL
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS model_versions (
            version TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            backend TEXT NOT NULL CHECK (backend IN ('snownlp', 'char_nb')),
            artifact_sha256 TEXT,
            active BOOLEAN NOT NULL DEFAULT false,
            metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_model_versions_active
        ON model_versions (active) WHERE active = true
        """
    )
    op.execute(
        """
        INSERT INTO model_versions (
            version, display_name, backend, artifact_sha256, active, metrics
        )
        VALUES (
            'snownlp-0.12.3',
            'SnowNLP 情感分析',
            'snownlp',
            NULL,
            true,
            '{}'::jsonb
        )
        ON CONFLICT (version) DO NOTHING
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS analysis_jobs (
            id UUID PRIMARY KEY,
            session_id UUID NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            idempotency_key TEXT NOT NULL CHECK (char_length(idempotency_key) BETWEEN 16 AND 128),
            status TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'running', 'succeeded', 'partial', 'failed', 'canceled')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            started_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            canceled_at TIMESTAMPTZ,
            UNIQUE (session_id, idempotency_key)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS analysis_items (
            id UUID PRIMARY KEY,
            job_id UUID REFERENCES analysis_jobs(id) ON DELETE CASCADE,
            session_id UUID NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            position INTEGER NOT NULL CHECK (position >= 0),
            client_ref TEXT,
            text_redacted TEXT NOT NULL CHECK (char_length(text_redacted) > 0),
            pii_summary JSONB NOT NULL DEFAULT '{}'::jsonb,
            redaction_policy TEXT NOT NULL,
            source_length INTEGER NOT NULL CHECK (source_length BETWEEN 1 AND 1000),
            status TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'processing', 'succeeded', 'failed', 'canceled')),
            attempts SMALLINT NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            max_attempts SMALLINT NOT NULL DEFAULT 3 CHECK (max_attempts >= 1),
            available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            locked_at TIMESTAMPTZ,
            lease_expires_at TIMESTAMPTZ,
            pinyin TEXT,
            score DOUBLE PRECISION CHECK (score IS NULL OR (score >= 0 AND score <= 1)),
            label TEXT CHECK (label IS NULL OR label IN ('偏积极', '中性', '偏消极')),
            model_version TEXT NOT NULL DEFAULT 'snownlp-0.12.3',
            error_code TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            started_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS feedback (
            id BIGSERIAL PRIMARY KEY,
            item_id UUID NOT NULL REFERENCES analysis_items(id) ON DELETE CASCADE,
            session_id UUID NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            is_correct BOOLEAN NOT NULL,
            corrected_label TEXT CHECK (corrected_label IS NULL OR corrected_label IN ('偏积极', '中性', '偏消极')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (item_id, session_id)
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_jobs_session_created
        ON analysis_jobs (session_id, created_at DESC)
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_items_history_created
        ON analysis_items (session_id, created_at DESC, id DESC)
        WHERE status = 'succeeded'
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_items_history_label
        ON analysis_items (session_id, label, created_at DESC, id DESC)
        WHERE status = 'succeeded'
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_items_queue
        ON analysis_items (status, available_at, created_at)
        WHERE status IN ('queued', 'processing')
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_items_job_position
        ON analysis_items (job_id, position)
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_items_text_trgm
        ON analysis_items USING gin (text_redacted gin_trgm_ops)
        WHERE status = 'succeeded'
        """
    )

    if has_legacy_history:
        _migrate_legacy_history(bind)
        op.drop_table("history")


def downgrade() -> None:
    raise NotImplementedError(
        "Downgrade would discard migrated redacted history and is intentionally unsupported"
    )
