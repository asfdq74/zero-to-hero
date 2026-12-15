from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

LABEL_POSITIVE = "偏积极"
LABEL_NEUTRAL = "中性"
LABEL_NEGATIVE = "偏消极"
LABELS = (LABEL_NEGATIVE, LABEL_NEUTRAL, LABEL_POSITIVE)


def label_for_score(score: float) -> str:
    if score >= 0.6:
        return LABEL_POSITIVE
    if score <= 0.4:
        return LABEL_NEGATIVE
    return LABEL_NEUTRAL


@dataclass(frozen=True)
class ModelInfo:
    version: str
    display_name: str
    backend: str
    artifact_sha256: str | None = None
    active: bool = True
    metrics: dict[str, object] | None = None
    artifact_file: str | None = None
    created_at: object | None = None


@dataclass(frozen=True)
class ModelPrediction:
    score: float
    label: str


class SentimentModel(Protocol):
    @property
    def info(self) -> ModelInfo: ...

    @property
    def ready(self) -> bool: ...

    def load(self) -> None: ...

    def predict(self, text: str) -> ModelPrediction: ...
