from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Mapping

from dotenv import dotenv_values


def _as_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _as_int(value: str | None, default: int) -> int:
    if value is None or not value.strip():
        return default
    return int(value)


def _as_float(value: str | None, default: float) -> float:
    if value is None or not value.strip():
        return default
    return float(value)


@dataclass(frozen=True)
class Settings:
    database_url: str
    allowed_origins: tuple[str, ...] = ("http://localhost:3000",)
    cookie_secure: bool = True
    session_ttl_days: int = 30
    history_ttl_days: int = 30
    max_text_chars: int = 1000
    max_batch_items: int = 50
    max_batch_chars: int = 20_000
    db_pool_min: int = 1
    db_pool_max: int = 5
    worker_inprocess: bool = True
    worker_poll_seconds: float = 0.5
    worker_lease_seconds: int = 120
    worker_maintenance_seconds: int = 60
    worker_max_attempts: int = 3
    model_version: str | None = None
    model_artifact_dir: Path = Path(__file__).resolve().parents[1] / "artifacts"
    metrics_token: str | None = None

    @property
    def cookie_name(self) -> str:
        return "__Host-textlab_session" if self.cookie_secure else "textlab_session"

    def with_overrides(self, **changes: object) -> "Settings":
        return replace(self, **changes)

    @classmethod
    def from_env(
        cls,
        env_path: str | Path | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> "Settings":
        values = dict(os.environ if environ is None else environ)
        if env_path:
            file_values = dotenv_values(env_path)
            for key, value in file_values.items():
                if value is not None and key not in values:
                    values[key] = value

        origins = tuple(
            origin.strip()
            for origin in values.get("ALLOWED_ORIGINS", "http://localhost:3000").split(",")
            if origin.strip()
        )
        artifact_dir = values.get("MODEL_ARTIFACT_DIR") or str(
            Path(__file__).resolve().parents[1] / "artifacts"
        )

        return cls(
            database_url=values.get("DATABASE_URL", ""),
            allowed_origins=origins,
            cookie_secure=_as_bool(values.get("COOKIE_SECURE"), True),
            session_ttl_days=_as_int(values.get("SESSION_TTL_DAYS"), 30),
            history_ttl_days=_as_int(values.get("HISTORY_TTL_DAYS"), 30),
            max_text_chars=_as_int(values.get("MAX_TEXT_CHARS"), 1000),
            max_batch_items=_as_int(values.get("MAX_BATCH_ITEMS"), 50),
            max_batch_chars=_as_int(values.get("MAX_BATCH_CHARS"), 20_000),
            db_pool_min=_as_int(values.get("DB_POOL_MIN"), 1),
            db_pool_max=_as_int(values.get("DB_POOL_MAX"), 5),
            worker_inprocess=_as_bool(values.get("WORKER_INPROCESS"), True),
            worker_poll_seconds=_as_float(values.get("WORKER_POLL_SECONDS"), 0.5),
            worker_lease_seconds=_as_int(values.get("WORKER_LEASE_SECONDS"), 120),
            worker_maintenance_seconds=_as_int(
                values.get("WORKER_MAINTENANCE_SECONDS"), 60
            ),
            worker_max_attempts=_as_int(values.get("WORKER_MAX_ATTEMPTS"), 3),
            model_version=(values.get("MODEL_VERSION") or "").strip() or None,
            model_artifact_dir=Path(artifact_dir),
            metrics_token=(values.get("METRICS_TOKEN") or "").strip() or None,
        )
