"""Activate the evaluated multi-domain hashed linear model.

Revision ID: 0003_char_linear_multidomain_v1
Revises: 0002_char_nb_ccsd_v2
Create Date: 2026-12-16
"""
from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

revision = "0003_char_linear_multidomain_v1"
down_revision = "0002_char_nb_ccsd_v2"
branch_labels = None
depends_on = None

MODEL_VERSION = "char-linear-multidomain-v1"
PREVIOUS_MODEL_VERSION = "char-nb-ccsd-v2"
ARTIFACT_SHA256 = "12ba48a1e5bb77dd146ae927fab2982137e3ef0187b0670e7ebe860899ceefa7"
SNOWNLP_VERSION = "snownlp-0.12.3"
HARDWARE = {
    "os": "Ubuntu 24.04.4 LTS (Linux 7.0.0-1017-azure x86_64)",
    "cpu_count": 2,
    "memory_mib": 836,
    "python": "3.12.3",
}
SNOWNLP_TCM_METRICS = {
    "dataset": {
        "name": "Chinese Herbal Medicine Sentiment test holdout",
        "split": "test",
        "samples": 30097,
        "sha256": "4fcf50a1f2717b30f87733d456600dc123938c9c673d10968722c62bb76cbd0c",
        "license": "MIT declared in dataset card; no standalone LICENSE file",
        "scope": "TCM e-commerce product reviews; product-group split",
    },
    "role": "offline_baseline",
    "accuracy": 0.7467,
    "macro_f1": 0.5518,
    "per_class": {
        "偏消极": {
            "precision": 0.4419,
            "recall": 0.7984,
            "f1": 0.569,
            "support": 4286,
        },
        "中性": {
            "precision": 0.3256,
            "recall": 0.1471,
            "f1": 0.2026,
            "support": 4515,
        },
        "偏积极": {
            "precision": 0.905,
            "recall": 0.8634,
            "f1": 0.8837,
            "support": 21296,
        },
    },
    "latency_ms": {
        "mean": 5.48,
        "p50": 3.819,
        "p95": 13.877,
        "max": 75.026,
    },
    "load_time_ms": 4102.423,
    "rss_after_load_mb": 418.0,
    "stable_rss_mb": 422.5,
    "peak_rss_mb": 424.5,
    "hardware": HARDWARE,
}
METRICS = {
    "dataset": {
        "name": "Chinese Herbal Medicine Sentiment test holdout",
        "split": "test",
        "samples": 30097,
        "sha256": "4fcf50a1f2717b30f87733d456600dc123938c9c673d10968722c62bb76cbd0c",
        "license": "MIT declared in dataset card; no standalone LICENSE file",
        "scope": "TCM e-commerce product reviews; product-group split",
    },
    "selection": {
        "split": "validation_only",
        "seed": 42,
        "best_epoch": 3,
        "amazon_macro_f1": 0.7338,
        "tcm_macro_f1": 0.7526,
        "ccsd_macro_f1": 0.8059,
        "selection_score": 0.75574,
        "domain_shares": {"amazon": 0.45, "tcm": 0.45, "ccsd": 0.10},
        "samples_per_epoch": 180000,
        "feature_dim": 131072,
        "ngram_range": [1, 3],
    },
    "accuracy": 0.8767,
    "macro_f1": 0.7649,
    "bootstrap_ci_95": {
        "method": "stratified_by_true_label_percentile",
        "resamples": 2000,
        "seed": 42,
        "accuracy": [0.8735, 0.88],
        "macro_f1": [0.7587, 0.7711],
    },
    "per_class": {
        "偏消极": {
            "precision": 0.7317,
            "recall": 0.6867,
            "f1": 0.7085,
            "support": 4286,
        },
        "中性": {
            "precision": 0.6119,
            "recall": 0.6321,
            "f1": 0.6219,
            "support": 4515,
        },
        "偏积极": {
            "precision": 0.9617,
            "recall": 0.9668,
            "f1": 0.9642,
            "support": 21296,
        },
    },
    "confusion": {
        "偏消极": {"偏消极": 2943, "中性": 1205, "偏积极": 138},
        "中性": {"偏消极": 978, "中性": 2854, "偏积极": 683},
        "偏积极": {"偏消极": 101, "中性": 605, "偏积极": 20590},
    },
    "latency_ms": {
        "mean": 0.062,
        "p50": 0.046,
        "p95": 0.141,
        "max": 0.902,
    },
    "load_time_ms": 30.142,
    "rss_after_load_mb": 60.4,
    "stable_rss_mb": 64.7,
    "peak_rss_mb": 69.2,
    "artifact_bytes": 2099795,
    "artifact_sha256": ARTIFACT_SHA256,
    "hardware": HARDWARE,
    "baseline": {
        "version": SNOWNLP_VERSION,
        "accuracy": 0.7467,
        "macro_f1": 0.5518,
        "macro_f1_ci_95": [0.5459, 0.5577],
        "latency_p95_ms": 13.877,
        "load_time_ms": 4102.423,
        "stable_rss_mb": 422.5,
        "peak_rss_mb": 424.5,
    },
    "previous_model_on_primary_test": {
        "version": PREVIOUS_MODEL_VERSION,
        "accuracy": 0.4747,
        "macro_f1": 0.4249,
        "peak_rss_mb": 79.9,
    },
    "external_benchmarks": {
        "amazon_posthoc": {
            "samples": 3000,
            "accuracy": 0.747,
            "macro_f1": 0.7466,
            "macro_f1_ci_95": [0.7309, 0.7618],
        },
        "ccsd_regression": {
            "samples": 900,
            "accuracy": 0.8422,
            "macro_f1": 0.8423,
            "macro_f1_ci_95": [0.8169, 0.8666],
        },
        "smoke_sanity": {"samples": 6, "macro_f1": 0.8222},
    },
    "decision_policy_registered_before_test": True,
}
SNOWNLP_CCSD_METRICS = {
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
        "偏消极": {
            "precision": 0.389,
            "recall": 0.6833,
            "f1": 0.4958,
            "support": 300,
        },
        "中性": {
            "precision": 0.3649,
            "recall": 0.09,
            "f1": 0.1444,
            "support": 300,
        },
        "偏积极": {
            "precision": 0.5151,
            "recall": 0.5133,
            "f1": 0.5142,
            "support": 300,
        },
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


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "ALTER TABLE model_versions "
            "DROP CONSTRAINT IF EXISTS model_versions_backend_check"
        )
    )
    bind.execute(
        sa.text(
            "ALTER TABLE model_versions "
            "ADD CONSTRAINT model_versions_backend_check "
            "CHECK (backend IN ('snownlp', 'char_nb', 'char_linear'))"
        )
    )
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
            "metrics": json.dumps(SNOWNLP_TCM_METRICS, ensure_ascii=False),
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
                '字符哈希逻辑回归（多领域 v1）',
                'char_linear',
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
            f"ALTER COLUMN model_version SET DEFAULT '{MODEL_VERSION}'"
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "ALTER TABLE analysis_items "
            f"ALTER COLUMN model_version SET DEFAULT '{PREVIOUS_MODEL_VERSION}'"
        )
    )
    bind.execute(
        sa.text("UPDATE model_versions SET active = false WHERE version = :version"),
        {"version": MODEL_VERSION},
    )
    bind.execute(
        sa.text("DELETE FROM model_versions WHERE version = :version"),
        {"version": MODEL_VERSION},
    )
    bind.execute(
        sa.text(
            """
            UPDATE model_versions
            SET active = true
            WHERE version = :version
            """
        ),
        {"version": PREVIOUS_MODEL_VERSION},
    )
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
            "metrics": json.dumps(SNOWNLP_CCSD_METRICS, ensure_ascii=False),
        },
    )
    bind.execute(
        sa.text(
            "ALTER TABLE model_versions "
            "DROP CONSTRAINT IF EXISTS model_versions_backend_check"
        )
    )
    bind.execute(
        sa.text(
            "ALTER TABLE model_versions "
            "ADD CONSTRAINT model_versions_backend_check "
            "CHECK (backend IN ('snownlp', 'char_nb'))"
        )
    )
