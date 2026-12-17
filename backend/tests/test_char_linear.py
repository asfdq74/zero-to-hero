from __future__ import annotations

import base64
import hashlib
import json
from array import array
from pathlib import Path

import pytest

from textlab.features import hashed_char_ngrams
from textlab.models.base import LABELS, ModelInfo
from textlab.models.char_linear import (
    ARTIFACT_FORMAT_VERSION,
    CharHashedLogisticRegression,
)
from textlab.models.registry import ModelRegistry

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def test_hashed_char_ngrams_is_deterministic_and_normalizes_whitespace():
    first = hashed_char_ngrams(
        "服务 很好", ngram_range=(1, 2), feature_dim=256
    )
    second = hashed_char_ngrams(
        "服务很好", ngram_range=(1, 2), feature_dim=256
    )
    assert first == second
    assert len(first) == len(set(first))
    assert hashed_char_ngrams("   ") == ()
    with pytest.raises(ValueError, match="power of two"):
        hashed_char_ngrams("test", feature_dim=100)


def test_shipped_char_linear_artifact_loads_and_predicts():
    path = BACKEND_ROOT / "artifacts" / "char-linear-multidomain-v1.json"
    raw = path.read_bytes()
    model = CharHashedLogisticRegression(
        ModelInfo(
            version="char-linear-multidomain-v1",
            display_name="test",
            backend="char_linear",
            artifact_sha256=hashlib.sha256(raw).hexdigest(),
            active=False,
            metrics={},
        ),
        path,
    )
    model.load()
    assert model.ready
    assert model.predict("服务很好，非常满意").label in LABELS
    assert 0.0 <= model.predict("服务很好，非常满意").score <= 1.0


def test_char_linear_rejects_tampered_artifact(tmp_path: Path):
    path = tmp_path / "tampered.json"
    path.write_text('{"tampered":true}', encoding="utf-8")
    tampered = CharHashedLogisticRegression(
        ModelInfo(
            version="tampered",
            display_name="test",
            backend="char_linear",
            artifact_sha256="0" * 64,
            active=False,
            metrics={},
        ),
        path,
    )
    with pytest.raises(ValueError, match="checksum mismatch"):
        tampered.load()


def test_char_linear_rejects_invalid_weight_length(tmp_path: Path):
    encoded = base64.b64encode(array("f", [0.0, 0.0, 0.0]).tobytes()).decode(
        "ascii"
    )
    payload = {
        "format_version": ARTIFACT_FORMAT_VERSION,
        "model_type": "char_hashed_logistic",
        "labels": list(LABELS),
        "ngram_range": [1, 2],
        "feature_dim": 8,
        "normalization": "inverse_sqrt_unique_bucket_count",
        "weights_base64": encoded,
        "biases_base64": encoded,
    }
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    model = CharHashedLogisticRegression(
        ModelInfo(
            version="bad",
            display_name="bad",
            backend="char_linear",
            artifact_sha256=None,
            active=False,
            metrics={},
        ),
        path,
    )
    with pytest.raises(ValueError, match="weights length mismatch"):
        model.load()


def test_registry_creates_char_linear_backend(tmp_path: Path):
    class Settings:
        model_artifact_dir = tmp_path

    registry = ModelRegistry(repository=None, settings=Settings())
    info = ModelInfo(
        version="linear",
        display_name="linear",
        backend="char_linear",
        artifact_sha256=None,
        active=False,
        metrics={},
    )
    model = registry._create(info)
    assert isinstance(model, CharHashedLogisticRegression)
