"""Activate the evaluated lightweight character n-gram model.

Revision ID: 0002_char_nb_ccsd_v2
Revises: 0001_textlab_v2
Create Date: 2026-12-15
"""
from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

revision = "0002_char_nb_ccsd_v2"
down_revision = "0001_textlab_v2"
branch_labels = None
depends_on = None

MODEL_VERSION = "char-nb-ccsd-v2"
ARTIFACT_SHA256 = "3446639528e32eff1e840d06628b0cc2d65bf4d65cced7df201625529933fb7e"
SNOWNLP_VERSION = "snownlp-0.12.3"
SNOWNLP_METRICS = {
    "dataset": {
        "name": "CCSD v1",
        "split": "test",
        "samples": 900,
        "sha256": "7b40d8c9794ba522af728dbcbb5c4d828bf1dd6a99e97b95b201c9517283c0f3",
        "license": "Apache-2.0",
        "scope": "colloquial Chinese reviews with linguistic perturbations",
    },
    "role": "offline_baseline",
    "macro_f1": 0.3848,
    "per_class": {
        "偏消极": {"precision": 0.389, "recall": 0.6833, "f1": 0.4958, "support": 300},
        "中性": {"precision": 0.3649, "recall": 0.09, "f1": 0.1444, "support": 300},
        "偏积极": {"precision": 0.5151, "recall": 0.5133, "f1": 0.5142, "support": 300},
    },
    "latency_ms": {"mean": 4.453, "p50": 4.291, "p95": 6.354, "max": 9.414},
    "load_time_ms": 1728.707,
    "rss_after_load_mb": 406.5,
    "stable_rss_mb": 406.6,
    "peak_rss_mb": 407.6,
    "hardware": {
        "os": "Ubuntu 24.04 (Linux 7.0.0-1017-azure x86_64)",
        "cpu_count": 2,
        "memory_mib": 836,
        "python": "3.12.3",
    },
}
METRICS = {
    "dataset": {
        "name": "CCSD v1",
        "split": "test",
        "samples": 900,
        "sha256": "7b40d8c9794ba522af728dbcbb5c4d828bf1dd6a99e97b95b201c9517283c0f3",
        "license": "Apache-2.0",
        "scope": "colloquial Chinese reviews with linguistic perturbations",
    },
    "selection": {
        "split": "validation",
        "seed": 42,
        "ccsd_train_rows": 4200,
        "calibration_smoke_rows": 18,
        "calibration_weight": 20,
        "weighted_training_rows": 4560,
        "validation_macro_f1": 0.8468,
        "smoke_macro_f1": 0.8222,
        "superseded_v1_reason": "OOD sanity check mislabeled common positive sentences",
    },
    "macro_f1": 0.8647,
    "per_class": {
        "偏消极": {"precision": 0.884, "recall": 0.8633, "f1": 0.8735, "support": 300},
        "中性": {"precision": 0.819, "recall": 0.89, "f1": 0.853, "support": 300},
        "偏积极": {"precision": 0.8968, "recall": 0.84, "f1": 0.8675, "support": 300},
    },
    "latency_ms": {"mean": 0.128, "p50": 0.113, "p95": 0.185, "max": 2.333},
    "load_time_ms": 72.518,
    "rss_after_load_mb": 44.0,
    "stable_rss_mb": 44.2,
    "peak_rss_mb": 50.8,
    "artifact_bytes": 2513339,
    "artifact_sha256": ARTIFACT_SHA256,
    "hardware": {
        "os": "Ubuntu 24.04 (Linux 7.0.0-1017-azure x86_64)",
        "cpu_count": 2,
        "memory_mib": 836,
        "python": "3.12.3",
    },
    "baseline": {
        "version": "snownlp-0.12.3",
        "macro_f1": 0.3848,
        "latency_p95_ms": 6.354,
        "load_time_ms": 1728.707,
        "stable_rss_mb": 406.6,
        "peak_rss_mb": 407.6,
    },
    "decision_policy_registered_before_test": True,
}


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text("UPDATE model_versions SET active = false WHERE active = true"))
    bind.execute(
        sa.text(
            """
            UPDATE model_versions
            SET metrics = CAST(:metrics AS jsonb)
            WHERE version = :version
            """
        ),
        {
            "version": SNOWNLP_VERSION,
            "metrics": json.dumps(SNOWNLP_METRICS, ensure_ascii=False),
        },
    )
    bind.execute(
        sa.text(
            """
            INSERT INTO model_versions (
                version, display_name, backend, artifact_sha256, active, metrics
            )
            VALUES (
                :version,
                '字符 N-gram 朴素贝叶斯（CCSD v2）',
                'char_nb',
                :artifact_sha256,
                true,
                CAST(:metrics AS jsonb)
            )
            ON CONFLICT (version) DO UPDATE
            SET display_name = EXCLUDED.display_name,
                backend = EXCLUDED.backend,
                artifact_sha256 = EXCLUDED.artifact_sha256,
                active = true,
                metrics = EXCLUDED.metrics
            """
        ),
        {
            "version": MODEL_VERSION,
            "artifact_sha256": ARTIFACT_SHA256,
            "metrics": json.dumps(METRICS, ensure_ascii=False),
        },
    )
    bind.execute(
        sa.text(
            "ALTER TABLE analysis_items "
            "ALTER COLUMN model_version SET DEFAULT 'char-nb-ccsd-v2'"
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "ALTER TABLE analysis_items "
            "ALTER COLUMN model_version SET DEFAULT 'snownlp-0.12.3'"
        )
    )
    bind.execute(
        sa.text(
            "UPDATE model_versions SET active = false WHERE version = :version"
        ),
        {"version": MODEL_VERSION},
    )
    bind.execute(
        sa.text(
            """
            UPDATE model_versions
            SET active = true, metrics = '{}'::jsonb
            WHERE version = 'snownlp-0.12.3'
            """
        )
    )
