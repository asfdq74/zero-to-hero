from __future__ import annotations

import argparse
import array
import base64
import hashlib
import json
import math
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from textlab.features import hashed_char_ngrams
from textlab.models.base import LABELS

DOMAINS = ("amazon", "tcm", "ccsd")
LABEL_INDEX = {label: index for index, label in enumerate(LABELS)}


def _read_jsonl(path: Path) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    with path.open("r", encoding="utf-8", newline="") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            record = json.loads(line)
            text = str(record["text"]).strip()
            label = str(record["label"])
            if not text:
                raise ValueError(
                    f"empty text in {path.name} at line {line_number}"
                )
            if label not in LABEL_INDEX:
                raise ValueError(
                    f"unsupported label in {path.name} at line "
                    f"{line_number}: {label}"
                )
            rows.append((text, label))
    if not rows:
        raise ValueError(f"dataset is empty: {path}")
    return rows


def _logits(
    buckets: tuple[int, ...],
    weights: list[float],
    biases: list[float],
) -> tuple[float, float, float]:
    if not buckets:
        return biases[0], biases[1], biases[2]
    scale = 1.0 / math.sqrt(len(buckets))
    negative = neutral = positive = 0.0
    for bucket in buckets:
        offset = bucket * 3
        negative += weights[offset]
        neutral += weights[offset + 1]
        positive += weights[offset + 2]
    return (
        biases[0] + negative * scale,
        biases[1] + neutral * scale,
        biases[2] + positive * scale,
    )


def _probabilities(logits: tuple[float, float, float]) -> tuple[float, float, float]:
    maximum = max(logits)
    values = tuple(math.exp(value - maximum) for value in logits)
    total = sum(values)
    return values[0] / total, values[1] / total, values[2] / total


def _predict_label(
    buckets: tuple[int, ...],
    weights: list[float],
    biases: list[float],
) -> str:
    probabilities = _probabilities(_logits(buckets, weights, biases))
    return LABELS[max(range(len(LABELS)), key=probabilities.__getitem__)]


def _macro_f1(actual: list[str], predicted: list[str]) -> dict[str, object]:
    confusion = {label: Counter() for label in LABELS}
    for expected, received in zip(actual, predicted, strict=True):
        confusion[expected][received] += 1
    per_class: dict[str, float] = {}
    for label in LABELS:
        true_positive = confusion[label][label]
        predicted_count = sum(confusion[item][label] for item in LABELS)
        actual_count = sum(confusion[label][item] for item in LABELS)
        precision = true_positive / predicted_count if predicted_count else 0.0
        recall = true_positive / actual_count if actual_count else 0.0
        per_class[label] = (
            2 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )
    correct = sum(
        1
        for expected, received in zip(actual, predicted, strict=True)
        if expected == received
    )
    return {
        "accuracy": round(correct / len(actual), 4),
        "macro_f1": round(sum(per_class.values()) / len(LABELS), 4),
        "per_class_f1": {
            label: round(value, 4) for label, value in per_class.items()
        },
    }


def _evaluate(
    rows: list[tuple[str, str]],
    weights: list[float],
    biases: list[float],
    *,
    ngram_range: tuple[int, int],
    feature_dim: int,
) -> dict[str, object]:
    actual: list[str] = []
    predicted: list[str] = []
    for text, label in rows:
        buckets = hashed_char_ngrams(
            text,
            ngram_range=ngram_range,
            feature_dim=feature_dim,
        )
        actual.append(label)
        predicted.append(_predict_label(buckets, weights, biases))
    return _macro_f1(actual, predicted)


def _encode_float32(values: list[float]) -> str:
    packed = array.array("f", values)
    if sys.byteorder != "little":
        packed.byteswap()
    return base64.b64encode(packed.tobytes()).decode("ascii")


def train_model(
    *,
    train_by_domain: dict[str, list[tuple[str, str]]],
    valid_by_domain: dict[str, list[tuple[str, str]]],
    version: str,
    display_name: str,
    feature_dim: int,
    ngram_range: tuple[int, int],
    epochs: int,
    learning_rate: float,
    samples_per_epoch: int,
    domain_shares: dict[str, float],
    seed: int,
) -> tuple[dict[str, object], list[float], list[float]]:
    if any(domain not in train_by_domain for domain in DOMAINS):
        raise ValueError("missing training domain")
    if any(domain not in valid_by_domain for domain in DOMAINS):
        raise ValueError("missing validation domain")
    if abs(sum(domain_shares.values()) - 1.0) > 1e-9:
        raise ValueError("domain shares must sum to 1")

    strata: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for domain in DOMAINS:
        for label in LABELS:
            rows = [row for row in train_by_domain[domain] if row[1] == label]
            if not rows:
                raise ValueError(f"empty training stratum: {domain}/{label}")
            strata[(domain, label)] = rows

    weights = [0.0] * (feature_dim * len(LABELS))
    biases = [0.0] * len(LABELS)
    best_weights = list(weights)
    best_biases = list(biases)
    best_score = -1.0
    best_epoch = 0
    history: list[dict[str, object]] = []

    for epoch in range(1, epochs + 1):
        rng = random.Random(seed * 1000 + epoch)
        epoch_rows: list[tuple[str, str]] = []
        for domain in DOMAINS:
            per_class = round(
                samples_per_epoch * domain_shares[domain] / len(LABELS)
            )
            for label in LABELS:
                pool = strata[(domain, label)]
                epoch_rows.extend(rng.choices(pool, k=per_class))
        rng.shuffle(epoch_rows)

        epoch_rate = learning_rate / math.sqrt(epoch)
        for text, label in epoch_rows:
            buckets = hashed_char_ngrams(
                text,
                ngram_range=ngram_range,
                feature_dim=feature_dim,
            )
            if not buckets:
                continue
            scale = 1.0 / math.sqrt(len(buckets))
            probabilities = _probabilities(_logits(buckets, weights, biases))
            target = LABEL_INDEX[label]
            errors = (
                probabilities[0] - (1.0 if target == 0 else 0.0),
                probabilities[1] - (1.0 if target == 1 else 0.0),
                probabilities[2] - (1.0 if target == 2 else 0.0),
            )
            biases[0] -= epoch_rate * errors[0]
            biases[1] -= epoch_rate * errors[1]
            biases[2] -= epoch_rate * errors[2]
            step = epoch_rate * scale
            for bucket in buckets:
                offset = bucket * 3
                weights[offset] -= step * errors[0]
                weights[offset + 1] -= step * errors[1]
                weights[offset + 2] -= step * errors[2]

        validation: dict[str, dict[str, object]] = {}
        for domain in DOMAINS:
            validation[domain] = _evaluate(
                valid_by_domain[domain],
                weights,
                biases,
                ngram_range=ngram_range,
                feature_dim=feature_dim,
            )
        score = (
            0.4 * float(validation["amazon"]["macro_f1"])
            + 0.4 * float(validation["tcm"]["macro_f1"])
            + 0.2 * float(validation["ccsd"]["macro_f1"])
        )
        entry = {
            "epoch": epoch,
            "learning_rate": round(epoch_rate, 6),
            "validation": validation,
            "selection_score": round(score, 6),
        }
        history.append(entry)
        print(json.dumps(entry, ensure_ascii=False), flush=True)
        if score > best_score:
            best_score = score
            best_epoch = epoch
            best_weights = list(weights)
            best_biases = list(biases)

    artifact: dict[str, object] = {
        "format_version": 1,
        "model_type": "char_hashed_logistic",
        "labels": list(LABELS),
        "ngram_range": list(ngram_range),
        "feature_dim": feature_dim,
        "normalization": "inverse_sqrt_unique_bucket_count",
        "weights_base64": _encode_float32(best_weights),
        "biases_base64": _encode_float32(best_biases),
        "training": {
            "version": version,
            "display_name": display_name,
            "domains": list(DOMAINS),
            "domain_shares": domain_shares,
            "train_rows": {
                domain: len(train_by_domain[domain]) for domain in DOMAINS
            },
            "train_label_counts": {
                domain: dict(
                    Counter(label for _, label in train_by_domain[domain])
                )
                for domain in DOMAINS
            },
            "validation_rows": {
                domain: len(valid_by_domain[domain]) for domain in DOMAINS
            },
            "epochs": epochs,
            "best_epoch": best_epoch,
            "samples_per_epoch": samples_per_epoch,
            "initial_learning_rate": learning_rate,
            "seed": seed,
            "selection_formula": (
                "0.4*amazon_macro_f1 + 0.4*tcm_macro_f1 + "
                "0.2*ccsd_macro_f1"
            ),
            "history": history,
        },
    }
    return artifact, best_weights, best_biases


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Train a hashed character n-gram logistic model"
    )
    for domain in DOMAINS:
        parser.add_argument(
            f"--{domain}-train",
            type=Path,
            required=True,
            help=f"{domain} training JSONL",
        )
        parser.add_argument(
            f"--{domain}-valid",
            type=Path,
            required=True,
            help=f"{domain} validation JSONL",
        )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--feature-dim", type=int, default=131_072)
    parser.add_argument("--min-ngram", type=int, default=1)
    parser.add_argument("--max-ngram", type=int, default=3)
    parser.add_argument("--epochs", type=int, default=4)
    parser.add_argument("--learning-rate", type=float, default=0.45)
    parser.add_argument("--samples-per-epoch", type=int, default=180_000)
    parser.add_argument("--amazon-share", type=float, default=0.45)
    parser.add_argument("--tcm-share", type=float, default=0.45)
    parser.add_argument("--ccsd-share", type=float, default=0.10)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    train_by_domain = {
        domain: _read_jsonl(getattr(args, f"{domain}_train"))
        for domain in DOMAINS
    }
    valid_by_domain = {
        domain: _read_jsonl(getattr(args, f"{domain}_valid"))
        for domain in DOMAINS
    }
    domain_shares = {
        "amazon": args.amazon_share,
        "tcm": args.tcm_share,
        "ccsd": args.ccsd_share,
    }
    artifact, _, _ = train_model(
        train_by_domain=train_by_domain,
        valid_by_domain=valid_by_domain,
        version=args.version,
        display_name=args.name,
        feature_dim=args.feature_dim,
        ngram_range=(args.min_ngram, args.max_ngram),
        epochs=args.epochs,
        learning_rate=args.learning_rate,
        samples_per_epoch=args.samples_per_epoch,
        domain_shares=domain_shares,
        seed=args.seed,
    )
    payload = (
        json.dumps(
            artifact,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    summary = {
        "output": str(args.output),
        "bytes": len(payload),
        "sha256": digest,
        "version": args.version,
        "best_epoch": artifact["training"]["best_epoch"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
