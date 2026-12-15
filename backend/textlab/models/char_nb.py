from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from pathlib import Path

from .base import LABELS, ModelInfo, ModelPrediction


def char_ngrams(text: str, ngram_range: tuple[int, int] = (1, 3)) -> list[str]:
    normalized = "".join(text.split())
    tokens: list[str] = []
    for size in range(ngram_range[0], ngram_range[1] + 1):
        tokens.extend(
            normalized[index : index + size]
            for index in range(max(0, len(normalized) - size + 1))
        )
    return tokens


class CharNgramNaiveBayes:
    def __init__(self, info: ModelInfo, artifact_path: Path) -> None:
        self._info = info
        self.artifact_path = artifact_path
        self._counts: dict[str, Counter[str]] = {}
        self._class_totals: dict[str, int] = {}
        self._priors: dict[str, float] = {}
        self._vocab_size = 0
        self._alpha = 1.0
        self._ngram_range = (1, 3)
        self._ready = False

    @property
    def info(self) -> ModelInfo:
        return self._info

    @property
    def ready(self) -> bool:
        return self._ready

    @classmethod
    def train(
        cls,
        samples: list[tuple[str, str]],
        info: ModelInfo,
        artifact_path: Path,
        *,
        alpha: float = 0.2,
        ngram_range: tuple[int, int] = (1, 3),
    ) -> "CharNgramNaiveBayes":
        if alpha <= 0:
            raise ValueError("alpha must be greater than zero")
        if ngram_range[0] < 1 or ngram_range[1] < ngram_range[0]:
            raise ValueError("invalid ngram_range")
        counts: dict[str, Counter[str]] = {label: Counter() for label in LABELS}
        class_docs: Counter[str] = Counter()
        for text, label in samples:
            if label not in counts:
                continue
            class_docs[label] += 1
            counts[label].update(char_ngrams(text, ngram_range))
        vocab: set[str] = set()
        for counter in counts.values():
            vocab.update(counter)
        total_docs = sum(class_docs.values())
        if total_docs == 0:
            raise ValueError("training samples must contain at least one valid label")
        payload = {
            "format_version": 2,
            "labels": list(LABELS),
            "alpha": alpha,
            "ngram_range": list(ngram_range),
            "class_docs": dict(class_docs),
            "class_totals": {
                label: sum(counter.values()) for label, counter in counts.items()
            },
            "token_counts": {
                label: dict(counter) for label, counter in counts.items()
            },
            "vocab_size": len(vocab),
            "total_docs": total_docs,
        }
        artifact_path.parent.mkdir(parents=True, exist_ok=True)
        artifact_path.write_text(
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            encoding="utf-8",
        )
        checksum = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
        resolved_info = ModelInfo(
            version=info.version,
            display_name=info.display_name,
            backend="char_nb",
            artifact_sha256=checksum,
            active=info.active,
            metrics=info.metrics or {},
            artifact_file=str(artifact_path),
        )
        model = cls(resolved_info, artifact_path)
        model.load()
        return model

    def load(self) -> None:
        if self._ready:
            return
        raw = self.artifact_path.read_bytes()
        if (
            self._info.artifact_sha256
            and hashlib.sha256(raw).hexdigest() != self._info.artifact_sha256
        ):
            raise ValueError("model artifact checksum mismatch")
        payload = json.loads(raw.decode("utf-8"))
        if payload.get("labels") not in (None, list(LABELS)):
            raise ValueError("model artifact label mapping is incompatible")
        self._counts = {
            label: Counter(payload["token_counts"].get(label, {})) for label in LABELS
        }
        self._class_totals = {
            label: int(payload["class_totals"].get(label, 0)) for label in LABELS
        }
        total_docs = max(1, int(payload.get("total_docs", 1)))
        self._alpha = float(payload.get("alpha", 1.0))
        raw_range = payload.get("ngram_range", [1, 3])
        if not isinstance(raw_range, list) or len(raw_range) != 2:
            raise ValueError("invalid ngram_range in model artifact")
        self._ngram_range = (int(raw_range[0]), int(raw_range[1]))
        if self._alpha <= 0 or self._ngram_range[0] < 1:
            raise ValueError("invalid model artifact parameters")
        self._priors = {
            label: math.log(
                (int(payload["class_docs"].get(label, 0)) + self._alpha)
                / (total_docs + self._alpha * len(LABELS))
            )
            for label in LABELS
        }
        self._vocab_size = max(1, int(payload.get("vocab_size", 1)))
        self._ready = True

    def predict(self, text: str) -> ModelPrediction:
        if not self._ready:
            self.load()
        tokens = char_ngrams(text, self._ngram_range)
        scores: dict[str, float] = {}
        for label in LABELS:
            counts = self._counts[label]
            denominator = self._class_totals[label] + self._alpha * self._vocab_size
            score = self._priors[label]
            score += sum(
                math.log((counts[token] + self._alpha) / denominator)
                for token in tokens
            )
            scores[label] = score
        max_score = max(scores.values())
        exps = {label: math.exp(value - max_score) for label, value in scores.items()}
        total = sum(exps.values())
        probabilities = {label: value / total for label, value in exps.items()}
        label = max(probabilities, key=probabilities.get)
        score = round(
            probabilities["偏积极"] + 0.5 * probabilities["中性"], 2
        )
        return ModelPrediction(score=score, label=label)
