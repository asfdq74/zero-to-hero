from __future__ import annotations

import argparse
import gc
import hashlib
import json
import math
import platform
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from textlab.models.base import LABELS, ModelInfo, ModelPrediction
from textlab.models.char_nb import CharNgramNaiveBayes
from textlab.models.snownlp_model import SnowNLPModel


def _read_jsonl(path: Path) -> list[tuple[str, str]]:
    rows = []
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        record = json.loads(line)
        text = str(record["text"]).strip()
        label = str(record["label"])
        if not text:
            raise ValueError(f"empty text at line {line_number}")
        if label not in LABELS:
            raise ValueError(f"unsupported label at line {line_number}: {label}")
        rows.append((text, label))
    if not rows:
        raise ValueError("dataset is empty")
    return rows


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, math.ceil(percentile * len(ordered)) - 1)
    return round(ordered[max(0, index)], 3)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _current_rss_mb() -> float | None:
    status_path = Path("/proc/self/status")
    if not status_path.exists():
        return None
    for line in status_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("VmRSS:"):
            parts = line.split()
            if len(parts) >= 2:
                return round(int(parts[1]) / 1024, 1)
    return None


def _peak_rss_mb() -> float | None:
    try:
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        divisor = 1024 * 1024 if platform.system() == "Darwin" else 1024
        return round(peak / divisor, 1)
    except (ImportError, AttributeError):
        return None


def evaluate(
    samples: list[tuple[str, str]],
    model,
) -> tuple[dict, list[ModelPrediction]]:
    load_started = time.perf_counter()
    model.load()
    load_time_ms = round((time.perf_counter() - load_started) * 1000, 3)
    gc.collect()
    rss_after_load_mb = _current_rss_mb()

    warmup_predictions = 0
    if samples:
        model.predict(samples[0][0])
        warmup_predictions = 1

    predictions: list[ModelPrediction] = []
    latencies_ms: list[float] = []
    for text, _label in samples:
        started = time.perf_counter()
        prediction = model.predict(text)
        latencies_ms.append((time.perf_counter() - started) * 1000)
        predictions.append(prediction)

    confusion = {actual: Counter() for actual in LABELS}
    per_class: dict[str, dict[str, float | int]] = {}
    for label in LABELS:
        true_positive = sum(
            1
            for (_, actual), prediction in zip(samples, predictions, strict=True)
            if actual == label and prediction.label == label
        )
        predicted = sum(1 for prediction in predictions if prediction.label == label)
        actual_count = sum(1 for _, actual in samples if actual == label)
        precision = true_positive / predicted if predicted else 0.0
        recall = true_positive / actual_count if actual_count else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )
        per_class[label] = {
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "support": actual_count,
        }
    for (_, actual), prediction in zip(samples, predictions, strict=True):
        confusion[actual][prediction.label] += 1

    gc.collect()
    rss_after_eval_mb = _current_rss_mb()
    actual_counts = Counter(actual for _, actual in samples)
    report = {
        "model_version": model.info.version,
        "display_name": model.info.display_name,
        "backend": model.info.backend,
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "samples": len(samples),
        "label_counts": {
            label: actual_counts.get(label, 0)
            for label in LABELS
        },
        "macro_f1": round(
            sum(float(per_class[label]["f1"]) for label in LABELS) / len(LABELS), 4
        ),
        "per_class": per_class,
        "confusion": {
            actual: {predicted: confusion[actual][predicted] for predicted in LABELS}
            for actual in LABELS
        },
        "latency_ms": {
            "mean": round(statistics.mean(latencies_ms), 3) if latencies_ms else 0.0,
            "p50": _percentile(latencies_ms, 0.50),
            "p95": _percentile(latencies_ms, 0.95),
            "max": round(max(latencies_ms), 3) if latencies_ms else 0.0,
        },
        "load_time_ms": load_time_ms,
        "warmup_predictions": warmup_predictions,
        "rss_after_load_mb": rss_after_load_mb,
        "rss_after_eval_mb": rss_after_eval_mb,
        "peak_rss_mb": _peak_rss_mb(),
    }
    return report, predictions


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate sentiment model on JSONL")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--backend", choices=("snownlp", "char_nb"), required=True)
    parser.add_argument("--artifact", type=Path)
    parser.add_argument("--version")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    samples = _read_jsonl(args.dataset)
    artifact_metadata: dict[str, object] = {}
    if args.backend == "snownlp":
        model = SnowNLPModel()
    else:
        if not args.artifact:
            parser.error("--artifact is required for char_nb")
        artifact_sha256 = _sha256(args.artifact)
        model = CharNgramNaiveBayes(
            ModelInfo(
                version=args.version or "char-nb-smoke-v1",
                display_name="轻量字符 N-gram 朴素贝叶斯",
                backend="char_nb",
                artifact_sha256=artifact_sha256,
                active=False,
                metrics={},
            ),
            args.artifact,
        )
        artifact_metadata = {
            "file": args.artifact.name,
            "bytes": args.artifact.stat().st_size,
            "sha256": artifact_sha256,
        }
    report, _ = evaluate(samples, model)
    report["dataset"] = {
        "file": args.dataset.name,
        "rows": len(samples),
        "sha256": _sha256(args.dataset),
    }
    report["artifact"] = artifact_metadata
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized + "\n", encoding="utf-8")
    print(serialized)


if __name__ == "__main__":
    main()
