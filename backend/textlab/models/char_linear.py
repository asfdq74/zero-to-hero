from __future__ import annotations

import base64
import hashlib
import json
import math
import sys
from array import array
from pathlib import Path

from textlab.features import hashed_char_ngrams

from .base import LABELS, ModelInfo, ModelPrediction

ARTIFACT_FORMAT_VERSION = 1


def _decode_float32(encoded: str, expected_length: int, label: str) -> array:
    try:
        raw = base64.b64decode(encoded.encode("ascii"), validate=True)
    except (ValueError, UnicodeEncodeError) as exc:
        raise ValueError(f"invalid {label} base64") from exc
    if len(raw) != expected_length * 4:
        raise ValueError(
            f"{label} length mismatch: expected {expected_length}, "
            f"got {len(raw) // 4}"
        )
    values = array("f")
    values.frombytes(raw)
    if sys.byteorder != "little":
        values.byteswap()
    if not all(math.isfinite(value) for value in values):
        raise ValueError(f"{label} contains non-finite values")
    return values


class CharHashedLogisticRegression:
    def __init__(self, info: ModelInfo, artifact_path: Path) -> None:
        self._info = info
        self.artifact_path = artifact_path
        self._weights = array("f")
        self._biases = array("f")
        self._feature_dim = 0
        self._ngram_range = (1, 3)
        self._ready = False

    @property
    def info(self) -> ModelInfo:
        return self._info

    @property
    def ready(self) -> bool:
        return self._ready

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
        if payload.get("format_version") != ARTIFACT_FORMAT_VERSION:
            raise ValueError("unsupported model artifact format")
        if payload.get("model_type") != "char_hashed_logistic":
            raise ValueError("unsupported model type")
        if payload.get("labels") != list(LABELS):
            raise ValueError("model artifact label mapping is incompatible")
        if payload.get("normalization") != "inverse_sqrt_unique_bucket_count":
            raise ValueError("unsupported feature normalization")

        feature_dim = int(payload["feature_dim"])
        if feature_dim <= 0 or feature_dim & (feature_dim - 1):
            raise ValueError("invalid feature_dim in model artifact")
        raw_range = payload.get("ngram_range")
        if not isinstance(raw_range, list) or len(raw_range) != 2:
            raise ValueError("invalid ngram_range in model artifact")
        ngram_range = (int(raw_range[0]), int(raw_range[1]))
        if ngram_range[0] < 1 or ngram_range[1] < ngram_range[0]:
            raise ValueError("invalid ngram_range in model artifact")

        weights = _decode_float32(
            str(payload["weights_base64"]),
            feature_dim * len(LABELS),
            "weights",
        )
        biases = _decode_float32(
            str(payload["biases_base64"]),
            len(LABELS),
            "biases",
        )
        self._weights = weights
        self._biases = biases
        self._feature_dim = feature_dim
        self._ngram_range = ngram_range
        self._ready = True

    def predict(self, text: str) -> ModelPrediction:
        if not self._ready:
            self.load()
        buckets = hashed_char_ngrams(
            text,
            ngram_range=self._ngram_range,
            feature_dim=self._feature_dim,
        )
        if buckets:
            scale = 1.0 / math.sqrt(len(buckets))
            weights = self._weights
            negative = neutral = positive = 0.0
            for bucket in buckets:
                offset = bucket * 3
                negative += weights[offset]
                neutral += weights[offset + 1]
                positive += weights[offset + 2]
            logits = (
                self._biases[0] + negative * scale,
                self._biases[1] + neutral * scale,
                self._biases[2] + positive * scale,
            )
        else:
            logits = tuple(float(value) for value in self._biases)

        max_logit = max(logits)
        exponentials = tuple(math.exp(value - max_logit) for value in logits)
        total = sum(exponentials)
        probabilities = tuple(value / total for value in exponentials)
        label_index = max(range(len(LABELS)), key=probabilities.__getitem__)
        score = round(probabilities[2] + 0.5 * probabilities[1], 2)
        return ModelPrediction(score=score, label=LABELS[label_index])
