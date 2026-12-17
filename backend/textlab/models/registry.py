from __future__ import annotations

from pathlib import Path
from typing import Callable

from .base import ModelInfo, SentimentModel
from .char_linear import CharHashedLogisticRegression
from .char_nb import CharNgramNaiveBayes
from .snownlp_model import SnowNLPModel

ModelFactory = Callable[[ModelInfo, Path], SentimentModel]


class ModelRegistry:
    def __init__(
        self,
        repository,
        settings,
        factory: ModelFactory | None = None,
    ) -> None:
        self.repository = repository
        self.settings = settings
        self._factory = factory
        self._model: SentimentModel | None = None
        self._info: ModelInfo | None = None

    def _default_info(self) -> ModelInfo:
        return ModelInfo(
            version="snownlp-default",
            display_name="SnowNLP 情感分析",
            backend="snownlp",
            active=True,
            metrics={},
        )

    @staticmethod
    def _coerce_info(raw: ModelInfo | dict | None) -> ModelInfo | None:
        if raw is None or isinstance(raw, ModelInfo):
            return raw
        return ModelInfo(
            version=str(raw["version"]),
            display_name=str(raw.get("display_name") or raw["version"]),
            backend=str(raw["backend"]),
            artifact_sha256=raw.get("artifact_sha256"),
            active=bool(raw.get("active", False)),
            metrics=raw.get("metrics") or {},
            artifact_file=raw.get("artifact_file"),
            created_at=raw.get("created_at"),
        )

    def _create(self, info: ModelInfo) -> SentimentModel:
        artifact = Path(info.artifact_file or "")
        if self._factory:
            return self._factory(info, artifact)
        if info.backend == "snownlp":
            return SnowNLPModel(info)
        if info.backend == "char_nb":
            path = (
                artifact
                if info.artifact_file
                else self.settings.model_artifact_dir / f"{info.version}.json"
            )
            return CharNgramNaiveBayes(info, path)
        if info.backend == "char_linear":
            path = (
                artifact
                if info.artifact_file
                else self.settings.model_artifact_dir / f"{info.version}.json"
            )
            return CharHashedLogisticRegression(info, path)
        raise ValueError(f"unsupported model backend: {info.backend}")

    def load(self) -> None:
        info = None
        if self.settings.model_version and hasattr(self.repository, "get_model_info"):
            info = self._coerce_info(
                self.repository.get_model_info(self.settings.model_version)
            )
        if info is None and hasattr(self.repository, "get_active_model"):
            info = self._coerce_info(self.repository.get_active_model())
        info = info or self._default_info()
        model = self._create(info)
        model.load()
        self._model = model
        self._info = info

    @property
    def ready(self) -> bool:
        return self._model is not None and self._model.ready

    @property
    def active_info(self) -> ModelInfo:
        if self._info is None:
            raise RuntimeError("model registry is not loaded")
        return self._info

    def model_for(self, version: str | None = None) -> SentimentModel:
        if self._model is None:
            self.load()
        if self._model is None:
            raise RuntimeError("model registry is not loaded")
        if version and version != self._model.info.version:
            raise LookupError("requested model version is not active")
        return self._model
