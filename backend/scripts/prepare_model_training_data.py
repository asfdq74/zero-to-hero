from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

LABELS = ("偏消极", "中性", "偏积极")
AMAZON_LABEL_MAP = {
    "negative": "偏消极",
    "neutral": "中性",
    "positive": "偏积极",
}
CCSD_LABEL_MAP = {"0": "偏积极", "1": "中性", "2": "偏消极"}
TCM_LABEL_MAP = {
    "negative": "偏消极",
    "neutral": "中性",
    "positive": "偏积极",
}

AMAZON_COMMIT = "0f4d140251eda600db2be6ecd8f92dce454be2b7"
AMAZON_SPLITS = {
    "train": {
        "bytes": 21_839_388,
        "sha256": "4d847b1d300e52c3a67cc863727dfe24d7fc7c35350aa21767a9b5536af51911",
    },
    "valid": {
        "bytes": 539_915,
        "sha256": "c1b20e7b276ce73f9f477e5c0b0359aed101373098bbb9464e2dfe7ae514903f",
    },
    "test": {
        "bytes": 547_674,
        "sha256": "5e44c1335c36d5694dc50bff125d0a0c0d4b869968c06fa54ef43606767acce3",
    },
}
CCSD_BYTES = 692_546
CCSD_SHA256 = "37acf0a58ba04387fdbfac4d6d69244f3757e0635487481953d2a264287f047c"
TCM_REVISION = "6b2b55d97dd3b99b917aa637da501357f7b8adc0"
TCM_FILES = {
    "train": {
        "bytes": 24_818_338,
        "sha256": "d322591bfb6cb0714d0d90cc6243072e893e1ea0cd0986e06d7b3a8ffac5cb12",
    },
    "validation": {
        "bytes": 2_761_919,
        "sha256": "6b28b01620ae26bb008268d242739d14d10515274b0d47f85923e8aaaa45ad0f",
    },
}


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _verify_file(
    path: Path,
    *,
    expected_bytes: int,
    expected_sha256: str,
    label: str,
) -> bytes:
    payload = path.read_bytes()
    if len(payload) != expected_bytes:
        raise ValueError(
            f"{label} size mismatch: expected {expected_bytes}, got {len(payload)}"
        )
    digest = _sha256_bytes(payload)
    if digest != expected_sha256:
        raise ValueError(
            f"{label} sha256 mismatch: expected {expected_sha256}, got {digest}"
        )
    return payload


def parse_amazon_rows(payload: bytes) -> list[dict[str, str]]:
    reader = csv.DictReader(
        io.StringIO(payload.decode("utf-8-sig"), newline="")
    )
    if reader.fieldnames != ["text", "label", "source"]:
        raise ValueError(f"unexpected Amazon columns: {reader.fieldnames}")
    rows: list[dict[str, str]] = []
    for index, raw in enumerate(reader):
        text = (raw.get("text") or "").strip()
        source_label = (raw.get("label") or "").strip()
        source = (raw.get("source") or "").strip()
        if not text or source_label not in AMAZON_LABEL_MAP:
            raise ValueError(f"invalid Amazon row {index + 2}")
        if source != "amazon_reviews_multi":
            raise ValueError(f"unexpected Amazon source at row {index + 2}")
        rows.append(
            {
                "source_index": str(index),
                "text": text,
                "label": AMAZON_LABEL_MAP[source_label],
            }
        )
    return rows


def clean_amazon_training_rows(
    rows: list[dict[str, str]],
) -> tuple[list[dict[str, str]], dict[str, int]]:
    labels_by_text: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        labels_by_text[row["text"]].add(row["label"])

    kept: list[dict[str, str]] = []
    seen: set[str] = set()
    excluded_conflicts = 0
    duplicates_removed = 0
    for row in rows:
        text = row["text"]
        if len(labels_by_text[text]) > 1:
            excluded_conflicts += 1
            continue
        if text in seen:
            duplicates_removed += 1
            continue
        seen.add(text)
        kept.append(row)
    return kept, {
        "input_rows": len(rows),
        "output_rows": len(kept),
        "excluded_conflicting_rows": excluded_conflicts,
        "duplicate_rows_removed": duplicates_removed,
    }


def clean_amazon_validation_rows(
    rows: list[dict[str, str]],
    training_texts: set[str],
) -> tuple[list[dict[str, str]], dict[str, int]]:
    labels_by_text: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        labels_by_text[row["text"]].add(row["label"])

    kept: list[dict[str, str]] = []
    seen: set[str] = set()
    excluded_conflicts = 0
    excluded_train_overlap = 0
    duplicates_removed = 0
    for row in rows:
        text = row["text"]
        if len(labels_by_text[text]) > 1:
            excluded_conflicts += 1
            continue
        if text in training_texts:
            excluded_train_overlap += 1
            continue
        if text in seen:
            duplicates_removed += 1
            continue
        seen.add(text)
        kept.append(row)
    return kept, {
        "input_rows": len(rows),
        "output_rows": len(kept),
        "excluded_conflicting_rows": excluded_conflicts,
        "excluded_train_overlap_rows": excluded_train_overlap,
        "duplicate_rows_removed": duplicates_removed,
    }


def parse_ccsd_rows(payload: bytes) -> list[dict[str, str]]:
    reader = csv.DictReader(
        io.StringIO(payload.decode("utf-8-sig"), newline="")
    )
    if reader.fieldnames != ["text", "label"]:
        raise ValueError(f"unexpected CCSD columns: {reader.fieldnames}")
    rows: list[dict[str, str]] = []
    for index, raw in enumerate(reader):
        text = (raw.get("text") or "").strip()
        source_label = (raw.get("label") or "").strip()
        if not text or source_label not in CCSD_LABEL_MAP:
            raise ValueError(f"invalid CCSD row {index + 2}")
        rows.append(
            {
                "source_index": str(index),
                "text": text,
                "label": CCSD_LABEL_MAP[source_label],
            }
        )
    if len(rows) != 6_000:
        raise ValueError(f"expected 6000 CCSD rows, got {len(rows)}")
    return rows


def split_ccsd_rows(
    rows: list[dict[str, str]],
    *,
    seed: int = 42,
    train_ratio: float = 0.70,
    valid_ratio: float = 0.15,
) -> dict[str, list[dict[str, str]]]:
    by_label: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        by_label[row["label"]].append(row)
    rng = random.Random(seed)
    splits: dict[str, list[dict[str, str]]] = {
        "train": [],
        "valid": [],
        "test": [],
    }
    for label in LABELS:
        items = list(by_label[label])
        rng.shuffle(items)
        train_end = int(len(items) * train_ratio)
        valid_end = train_end + int(len(items) * valid_ratio)
        splits["train"].extend(items[:train_end])
        splits["valid"].extend(items[train_end:valid_end])
        splits["test"].extend(items[valid_end:])
    for values in splits.values():
        rng.shuffle(values)
    return splits


def load_tcm_raw_rows(
    train_path: Path,
    validation_path: Path,
) -> tuple[list[tuple[str, str, str]], dict[str, object]]:
    _verify_file(
        train_path,
        expected_bytes=int(TCM_FILES["train"]["bytes"]),
        expected_sha256=str(TCM_FILES["train"]["sha256"]),
        label="TCM train parquet",
    )
    _verify_file(
        validation_path,
        expected_bytes=int(TCM_FILES["validation"]["bytes"]),
        expected_sha256=str(TCM_FILES["validation"]["sha256"]),
        label="TCM validation parquet",
    )
    try:
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise RuntimeError(
            "pyarrow is required for TCM parquet preparation; "
            "install backend/requirements-train.txt in a temporary environment"
        ) from exc

    rows: list[tuple[str, str, str]] = []
    for path in (train_path, validation_path):
        table = pq.read_table(
            path,
            columns=["review_text", "sentiment_label", "product_id"],
        )
        for text, label, product_id in zip(
            table["review_text"].to_pylist(),
            table["sentiment_label"].to_pylist(),
            table["product_id"].to_pylist(),
            strict=True,
        ):
            cleaned_text = (text or "").strip()
            if not cleaned_text or label not in TCM_LABEL_MAP:
                raise ValueError("invalid TCM review row")
            rows.append(
                (cleaned_text, TCM_LABEL_MAP[label], str(product_id))
            )
    return rows, {
        "repository": "https://huggingface.co/datasets/OpenModels/Chinese-Herbal-Medicine-Sentiment",
        "revision": TCM_REVISION,
        "source_rows": len(rows),
        "license_note": (
            "README and metadata declare MIT, but the repository has no "
            "standalone LICENSE file and the reviews were scraped from an "
            "e-commerce platform. Use for non-commercial research only."
        ),
    }


def build_tcm_splits(
    raw_rows: list[tuple[str, str, str]],
    *,
    seed: int = 42,
    train_ratio: float = 0.70,
    valid_ratio: float = 0.15,
) -> tuple[dict[str, list[dict[str, str]]], dict[str, object]]:
    labels_by_text: dict[str, set[str]] = defaultdict(set)
    first_seen: dict[str, tuple[str, str]] = {}
    product_counts: dict[str, Counter[str]] = defaultdict(Counter)
    conflicting_rows = 0
    for text, label, product_id in raw_rows:
        labels_by_text[text].add(label)
        first_seen.setdefault(text, (text, label))
        product_counts[text][product_id] += 1
    for text, _label, _product_id in raw_rows:
        if len(labels_by_text[text]) > 1:
            conflicting_rows += 1

    conflicting_texts = {
        text for text, labels in labels_by_text.items() if len(labels) > 1
    }
    primary_product: dict[str, str] = {}
    for text, counts in product_counts.items():
        if text in conflicting_texts:
            continue
        primary_product[text] = min(
            counts, key=lambda product: (-counts[product], product)
        )

    group_counts: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    label_index = {label: index for index, label in enumerate(LABELS)}
    unique_records = [
        (text, label)
        for text, (text, label) in first_seen.items()
        if text not in conflicting_texts
    ]
    totals = [0, 0, 0]
    for text, label in unique_records:
        index = label_index[label]
        totals[index] += 1
        group_counts[primary_product[text]][index] += 1

    split_names = ("train", "valid", "test")
    ratios = {
        "train": train_ratio,
        "valid": valid_ratio,
        "test": 1.0 - train_ratio - valid_ratio,
    }
    state = {name: [0, 0, 0] for name in split_names}
    rng = random.Random(seed)
    product_ids = list(group_counts)
    rng.shuffle(product_ids)
    product_ids.sort(
        key=lambda product: sum(group_counts[product]),
        reverse=True,
    )

    def objective(candidate: dict[str, list[int]]) -> float:
        value = 0.0
        for name in split_names:
            for index in range(len(LABELS)):
                expected = ratios[name] * totals[index]
                value += ((candidate[name][index] / expected) - 1.0) ** 2
        return value

    product_to_split: dict[str, str] = {}
    for product in product_ids:
        group = group_counts[product]
        best_split = split_names[0]
        best_score = float("inf")
        for name in split_names:
            candidate = {key: list(value) for key, value in state.items()}
            candidate[name] = [
                candidate[name][index] + group[index]
                for index in range(len(LABELS))
            ]
            score = objective(candidate)
            if score < best_score:
                best_score = score
                best_split = name
        product_to_split[product] = best_split
        state[best_split] = [
            state[best_split][index] + group[index]
            for index in range(len(LABELS))
        ]

    splits: dict[str, list[dict[str, str]]] = {
        "train": [],
        "valid": [],
        "test": [],
    }
    for text, label in unique_records:
        split = product_to_split[primary_product[text]]
        splits[split].append(
            {
                "source_index": str(len(splits[split])),
                "text": text,
                "label": label,
            }
        )
    audit = {
        "source_rows": len(raw_rows),
        "unique_texts": len(first_seen),
        "conflicting_unique_texts": len(conflicting_texts),
        "excluded_conflicting_rows": conflicting_rows,
        "deduplicated_rows": len(unique_records),
        "product_groups": {
            name: sum(1 for value in product_to_split.values() if value == name)
            for name in split_names
        },
        "split_ratios": {name: round(ratios[name], 4) for name in split_names},
        "seed": seed,
    }
    return splits, audit


def _write_jsonl(
    path: Path,
    rows: list[dict[str, str]],
    *,
    id_prefix: str,
) -> dict[str, object]:
    payload = "".join(
        json.dumps(
            {
                "id": f"{id_prefix}-{index:06d}",
                "text": row["text"],
                "label": row["label"],
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n"
        for index, row in enumerate(rows)
    ).encode("utf-8")
    path.write_bytes(payload)
    counts = Counter(row["label"] for row in rows)
    return {
        "file": path.name,
        "rows": len(rows),
        "label_counts": {label: counts.get(label, 0) for label in LABELS},
        "bytes": len(payload),
        "sha256": _sha256_bytes(payload),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Prepare verified multi-domain training and validation splits"
    )
    parser.add_argument("--amazon-train", type=Path, required=True)
    parser.add_argument("--amazon-valid", type=Path, required=True)
    parser.add_argument("--amazon-test", type=Path, required=True)
    parser.add_argument("--ccsd-csv", type=Path, required=True)
    parser.add_argument("--tcm-train", type=Path, required=True)
    parser.add_argument("--tcm-validation", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    amazon_payloads = {
        split: _verify_file(
            getattr(args, f"amazon_{split}"),
            expected_bytes=int(config["bytes"]),
            expected_sha256=str(config["sha256"]),
            label=f"Amazon {split}",
        )
        for split, config in AMAZON_SPLITS.items()
    }
    ccsd_payload = _verify_file(
        args.ccsd_csv,
        expected_bytes=CCSD_BYTES,
        expected_sha256=CCSD_SHA256,
        label="CCSD CSV",
    )
    tcm_raw_rows, tcm_source = load_tcm_raw_rows(
        args.tcm_train, args.tcm_validation
    )
    tcm_splits, tcm_audit = build_tcm_splits(tcm_raw_rows, seed=args.seed)

    amazon_raw = {
        split: parse_amazon_rows(payload)
        for split, payload in amazon_payloads.items()
    }
    amazon_train, amazon_train_audit = clean_amazon_training_rows(
        amazon_raw["train"]
    )
    training_texts = {row["text"] for row in amazon_train}
    amazon_valid, amazon_valid_audit = clean_amazon_validation_rows(
        amazon_raw["valid"], training_texts
    )
    amazon_test = amazon_raw["test"]

    ccsd_rows = parse_ccsd_rows(ccsd_payload)
    ccsd_splits = split_ccsd_rows(ccsd_rows, seed=args.seed)

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, object] = {
        "seed": args.seed,
        "datasets": {
            "amazon": {
                "repository": "https://github.com/tyqiangz/multilingual-sentiment-datasets",
                "commit": AMAZON_COMMIT,
                "license_note": (
                    "Upstream Amazon Reviews Multi is academic-research-only; "
                    "raw rows must not be redistributed."
                ),
                "audit": {
                    "train": amazon_train_audit,
                    "valid": amazon_valid_audit,
                    "test": {
                        "input_rows": len(amazon_test),
                        "official_view_preserved": True,
                    },
                },
                "splits": {},
            },
            "tcm": {
                **tcm_source,
                "audit": tcm_audit,
                "splits": {},
            },
            "ccsd": {
                "repository": "https://github.com/Xu-913/CCSD",
                "commit": "f6318214d20f88f8e60636d822abc8107ab5e3a8",
                "license_note": (
                    "Repository LICENSE is Apache-2.0; README states research "
                    "purposes. Raw rows are not redistributed."
                ),
                "splits": {},
            },
        },
    }
    datasets = manifest["datasets"]
    assert isinstance(datasets, dict)

    for split, rows in (
        ("train", amazon_train),
        ("valid", amazon_valid),
        ("test", amazon_test),
    ):
        datasets["amazon"]["splits"][split] = _write_jsonl(
            output_dir / f"amazon_{split}.jsonl",
            rows,
            id_prefix=f"amazon-{split}",
        )
    for split, rows in tcm_splits.items():
        datasets["tcm"]["splits"][split] = _write_jsonl(
            output_dir / f"tcm_{split}.jsonl",
            rows,
            id_prefix=f"tcm-{split}",
        )
    for split, rows in ccsd_splits.items():
        datasets["ccsd"]["splits"][split] = _write_jsonl(
            output_dir / f"ccsd_{split}.jsonl",
            rows,
            id_prefix=f"ccsd-{split}",
        )

    (output_dir / "training_data_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
