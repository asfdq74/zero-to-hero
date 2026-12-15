from __future__ import annotations

import logging
import signal
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from .config import Settings
from .models import ModelRegistry
from .redaction import model_input_for_redacted, pinyin_for_redacted
from .repository import TextLabRepository

logger = logging.getLogger("textlab.worker")


@dataclass(frozen=True)
class ProcessOutcome:
    claimed: bool
    succeeded: bool
    item_id: UUID | None = None


class Worker:
    def __init__(
        self,
        repository: TextLabRepository,
        registry: ModelRegistry,
        settings: Settings,
    ) -> None:
        self.repository = repository
        self.registry = registry
        self.settings = settings

    def run_once(self, *, job_id: UUID | None = None) -> ProcessOutcome:
        item = self.repository.claim_next_item(
            lease_seconds=self.settings.worker_lease_seconds,
            job_id=job_id,
        )
        if not item:
            return ProcessOutcome(claimed=False, succeeded=False)
        item_id = item["id"]
        try:
            model = self.registry.model_for(item.get("model_version"))
            prediction = model.predict(model_input_for_redacted(item["text_redacted"]))
            pinyin = pinyin_for_redacted(item["text_redacted"])
            stored = self.repository.complete_item(
                item_id=item_id,
                score=prediction.score,
                label=prediction.label,
                pinyin=pinyin,
                model_version=model.info.version,
            )
            return ProcessOutcome(
                claimed=True,
                succeeded=stored,
                item_id=item_id,
            )
        except LookupError:
            self.repository.fail_item(
                item_id=item_id,
                error_code="model_unavailable",
                retryable=False,
            )
            logger.warning("analysis item failed item_id=%s code=model_unavailable", item_id)
        except Exception as exc:
            code = type(exc).__name__
            self.repository.fail_item(
                item_id=item_id,
                error_code=code,
                retryable=True,
            )
            # Third-party exception messages can include the analyzed text.
            logger.error(
                "analysis item failed item_id=%s code=%s", item_id, code
            )
        return ProcessOutcome(claimed=True, succeeded=False, item_id=item_id)

    def run_forever(self, stop_event: threading.Event | None = None) -> None:
        stop = stop_event or threading.Event()
        next_maintenance = 0.0
        while not stop.is_set():
            now = time.monotonic()
            if now >= next_maintenance:
                try:
                    self.repository.cleanup_expired(self.settings.history_ttl_days)
                except Exception:
                    logger.exception("maintenance cleanup failed")
                next_maintenance = now + self.settings.worker_maintenance_seconds
            outcome = self.run_once()
            if not outcome.claimed:
                stop.wait(self.settings.worker_poll_seconds)


def main() -> None:
    from .db import Database
    from .logging_utils import configure_logging

    configure_logging()
    settings = Settings.from_env(
        env_path=Path(__file__).resolve().parents[1] / ".env"
    )
    database = Database(
        settings.database_url,
        min_size=settings.db_pool_min,
        max_size=settings.db_pool_max,
    )
    database.open()
    repository = TextLabRepository(database)
    registry = ModelRegistry(repository, settings)
    registry.load()
    worker = Worker(repository, registry, settings)
    stop = threading.Event()

    def request_stop(signum, frame):
        logger.info("worker shutdown signal=%s", signum)
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    try:
        worker.run_forever(stop)
    finally:
        database.close()


if __name__ == "__main__":
    main()
