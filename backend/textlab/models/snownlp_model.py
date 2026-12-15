from __future__ import annotations

from importlib.metadata import version

from .base import ModelInfo, ModelPrediction, label_for_score


class SnowNLPModel:
    def __init__(self, info: ModelInfo | None = None) -> None:
        package_version = version("snownlp")
        self._info = info or ModelInfo(
            version=f"snownlp-{package_version}",
            display_name="SnowNLP 情感分析",
            backend="snownlp",
            active=True,
            metrics={},
        )
        self._ready = False
        self._classify = None

    @property
    def info(self) -> ModelInfo:
        return self._info

    @property
    def ready(self) -> bool:
        return self._ready

    def load(self) -> None:
        if self._ready:
            return
        from snownlp.sentiment import classify

        self._classify = classify
        self._ready = True

    def predict(self, text: str) -> ModelPrediction:
        if not self._ready or self._classify is None:
            self.load()
        score = round(float(self._classify(text)), 2)
        return ModelPrediction(score=score, label=label_for_score(score))
