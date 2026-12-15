from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from textlab.config import Settings
from textlab.db import Database
from textlab.models.base import ModelInfo, ModelPrediction
from textlab.models.registry import ModelRegistry
from textlab.repository import TextLabRepository


class FixedModel:
    def __init__(self, info: ModelInfo, *, failing: bool = False) -> None:
        self._info = info
        self._ready = False
        self._failing = failing

    @property
    def info(self) -> ModelInfo:
        return self._info

    @property
    def ready(self) -> bool:
        return self._ready

    def load(self) -> None:
        self._ready = True

    def predict(self, text: str) -> ModelPrediction:
        if self._failing:
            raise RuntimeError("synthetic failure")
        if "糟糕" in text or "失望" in text:
            return ModelPrediction(score=0.12, label="偏消极")
        return ModelPrediction(score=0.88, label="偏积极")


@pytest.fixture(scope="session")
def test_database_url() -> str:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not configured")
    return url


@pytest.fixture(scope="session")
def database(test_database_url):
    db = Database(test_database_url, min_size=1, max_size=4)
    db.open()
    yield db
    db.close()


@pytest.fixture
def repo(database) -> TextLabRepository:
    return TextLabRepository(database)


@pytest.fixture
def settings(test_database_url) -> Settings:
    return Settings(
        database_url=test_database_url,
        allowed_origins=("http://testserver",),
        cookie_secure=False,
        worker_inprocess=False,
        worker_max_attempts=1,
        worker_poll_seconds=0.05,
        worker_lease_seconds=120,
    )


@pytest.fixture
def registry(repo, settings):
    model_registry = ModelRegistry(
        repo,
        settings,
        factory=lambda info, _path: FixedModel(info),
    )
    model_registry.load()
    return model_registry
