from __future__ import annotations

import csv
import hashlib
import importlib.util
import io
import sys
from pathlib import Path

import pytest

from textlab.models.base import ModelInfo, ModelPrediction

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_ROOT = BACKEND_ROOT / "scripts"


def _load_script(name: str):
    path = SCRIPTS_ROOT / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


prepare_amazon = _load_script("prepare_amazon_multilingual_test")
evaluate_models = _load_script("evaluate_models")


def _synthetic_amazon_csv() -> bytes:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=["text", "label", "source"])
    writer.writeheader()
    source = "amazon_reviews_multi"
    for index in range(1_000):
        writer.writerow(
            {
                "text": f"negative review {index}",
                "label": "negative",
                "source": source,
            }
        )
    for index in range(1_000):
        text = f"positive review {index}" if index < 2 else f"neutral review {index}"
        writer.writerow({"text": text, "label": "neutral", "source": source})
    for index in range(1_000):
        writer.writerow(
            {
                "text": f"positive review {index}",
                "label": "positive",
                "source": source,
            }
        )
    return output.getvalue().encode("utf-8")


def test_amazon_test_parser_maps_labels_and_finds_conflicts():
    rows = prepare_amazon.parse_rows(_synthetic_amazon_csv())
    assert len(rows) == 3_000
    assert rows[0]["id"] == "amazon-zh-test-0000"
    assert rows[0]["label"] == "偏消极"
    assert rows[999]["label"] == "偏消极"
    assert rows[1_000]["label"] == "中性"
    assert rows[2_999]["label"] == "偏积极"

    duplicates = prepare_amazon.analyze_duplicates(rows)
    assert duplicates["unique_texts"] == 2_998
    assert duplicates["duplicate_groups"] == 2
    assert duplicates["conflicting_duplicate_groups"] == 2
    assert duplicates["rows_in_conflicting_groups"] == 4
    assert all(group["conflicting"] for group in duplicates["groups"])

    clean_rows = prepare_amazon.clean_sensitivity_rows(rows)
    assert len(clean_rows) == 2_996
    assert prepare_amazon._label_counts(clean_rows) == {
        "偏消极": 1_000,
        "中性": 998,
        "偏积极": 998,
    }


def test_amazon_test_parser_rejects_invalid_header_and_source():
    with pytest.raises(ValueError, match="unexpected columns"):
        prepare_amazon.parse_rows(b"text,label\nok,positive\n")

    payload = _synthetic_amazon_csv().replace(
        b"amazon_reviews_multi", b"unexpected_source", 1
    )
    with pytest.raises(ValueError, match="unexpected source"):
        prepare_amazon.parse_rows(payload)


def test_verified_loader_rejects_checksum_mismatch(monkeypatch):
    payload = b"verified payload"
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(prepare_amazon, "_download", lambda _url: payload)

    loaded = prepare_amazon._load_verified(
        path=None,
        url="https://example.invalid/input.csv",
        expected_bytes=len(payload),
        expected_sha256=digest,
        label="test input",
    )
    assert loaded == payload
    with pytest.raises(ValueError, match="sha256 mismatch"):
        prepare_amazon._load_verified(
            path=None,
            url="https://example.invalid/input.csv",
            expected_bytes=len(payload),
            expected_sha256="0" * 64,
            label="test input",
        )


def test_classification_metrics_include_accuracy_and_confusion():
    actual = ["偏消极", "偏消极", "中性", "偏积极"]
    predicted = ["偏消极", "中性", "中性", "偏积极"]
    metrics = evaluate_models._classification_metrics(actual, predicted)

    assert metrics["accuracy"] == 0.75
    assert metrics["macro_f1"] == 0.7778
    assert metrics["per_class"]["偏消极"] == {
        "precision": 1.0,
        "recall": 0.5,
        "f1": 0.6667,
        "support": 2,
    }
    assert metrics["confusion"]["偏消极"] == {
        "偏消极": 1,
        "中性": 1,
        "偏积极": 0,
    }


def test_bootstrap_intervals_are_deterministic_and_bounded():
    actual = ["偏消极", "偏消极", "中性", "中性", "偏积极", "偏积极"]
    predicted = ["偏消极", "中性", "中性", "偏消极", "偏积极", "偏积极"]
    first = evaluate_models._bootstrap_confidence_intervals(actual, predicted)
    second = evaluate_models._bootstrap_confidence_intervals(actual, predicted)
    assert first == second
    for metric in ("accuracy", "macro_f1"):
        lower, upper = first[metric]
        assert 0.0 <= lower <= upper <= 1.0
    perfect = evaluate_models._bootstrap_confidence_intervals(actual, actual)
    assert perfect["accuracy"] == [1.0, 1.0]
    assert perfect["macro_f1"] == [1.0, 1.0]


class _FixedPredictionModel:
    def __init__(self) -> None:
        self.info = ModelInfo(
            version="fixed-test",
            display_name="fixed-test",
            backend="fixed",
            active=False,
            metrics={},
        )

    def load(self) -> None:
        return None

    def predict(self, text: str) -> ModelPrediction:
        if text == "bad":
            return ModelPrediction(score=0.1, label="偏消极")
        if text == "ok":
            return ModelPrediction(score=0.5, label="中性")
        return ModelPrediction(score=0.9, label="偏积极")


def test_evaluate_report_includes_bootstrap_confidence_intervals():
    samples = [
        ("bad", "偏消极"),
        ("ok", "中性"),
        ("good", "偏积极"),
    ]
    report, predictions = evaluate_models.evaluate(
        samples, _FixedPredictionModel()
    )
    assert len(predictions) == 3
    assert report["accuracy"] == 1.0
    assert report["macro_f1"] == 1.0
    assert report["bootstrap_ci_95"]["accuracy"] == [1.0, 1.0]
    assert report["bootstrap_ci_95"]["macro_f1"] == [1.0, 1.0]
