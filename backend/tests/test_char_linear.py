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
SCRIPTS_ROOT = BACKEND_ROOT / "scripts"


def _load_train_module():
    import importlib.util
    import sys

    name = "train_char_linear_test_module"
    spec = importlib.util.spec_from_file_location(
        name, SCRIPTS_ROOT / "train_char_linear.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


train_char_linear = _load_train_module()


def _synthetic_training_data():
    train = {
        "amazon": [
            ("服务很好，非常满意", "偏积极"),
            ("体验普通，符合预期", "中性"),
            ("质量糟糕，非常失望", "偏消极"),
            ("物流很快，包装完整", "偏积极"),
            ("东西一般，没有惊喜", "中性"),
            ("完全损坏，退货处理", "偏消极"),
        ],
        "tcm": [
            ("效果明显，身体舒服", "偏积极"),
            ("暂时没感觉，再观察", "中性"),
            ("吃了不舒服，没有效果", "偏消极"),
            ("药材很新，气味正常", "偏积极"),
            ("普通规格，价格一般", "中性"),
            ("包装破损，无法使用", "偏消极"),
        ],
        "ccsd": [
            ("真的满意，下次还来", "偏积极"),
            ("说不清，中规中矩", "中性"),
            ("太差了，非常后悔", "偏消极"),
        ],
    }
    return train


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


def test_train_and_load_char_linear_artifact(tmp_path: Path):
    train = _synthetic_training_data()
    artifact, _weights, _biases = train_char_linear.train_model(
        train_by_domain=train,
        valid_by_domain=train,
        version="char-linear-test",
        display_name="test",
        feature_dim=256,
        ngram_range=(1, 2),
        epochs=2,
        learning_rate=0.5,
        samples_per_epoch=30,
        domain_shares={"amazon": 0.45, "tcm": 0.45, "ccsd": 0.10},
        seed=42,
    )
    path = tmp_path / "model.json"
    path.write_text(
        json.dumps(artifact, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    raw = path.read_bytes()
    model = CharHashedLogisticRegression(
        ModelInfo(
            version="char-linear-test",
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
    assert len(artifact["training"]["history"]) == 2
    assert model.predict("服务很好，非常满意").label in LABELS
    assert 0.0 <= model.predict("服务很好，非常满意").score <= 1.0

    path.write_text('{"tampered":true}', encoding="utf-8")
    tampered = CharHashedLogisticRegression(
        ModelInfo(
            version="char-linear-test",
            display_name="test",
            backend="char_linear",
            artifact_sha256=model.info.artifact_sha256,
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
