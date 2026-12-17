from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

DATASET_NAME = "Multilingual Sentiment Datasets: Chinese test split"
DATASET_REPOSITORY = "https://github.com/tyqiangz/multilingual-sentiment-datasets"
DATASET_COMMIT = "0f4d140251eda600db2be6ecd8f92dce454be2b7"
DATASET_TEST_URL = (
    "https://raw.githubusercontent.com/tyqiangz/multilingual-sentiment-datasets/"
    f"{DATASET_COMMIT}/data/chinese/test.csv"
)
DATASET_LICENSE_URL = (
    "https://raw.githubusercontent.com/tyqiangz/multilingual-sentiment-datasets/"
    f"{DATASET_COMMIT}/LICENSE"
)
DATASET_TEST_BYTES = 547_674
DATASET_TEST_SHA256 = (
    "5e44c1335c36d5694dc50bff125d0a0c0d4b869968c06fa54ef43606767acce3"
)
DATASET_LICENSE_BYTES = 11_357
DATASET_LICENSE_SHA256 = (
    "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4"
)
UPSTREAM_DATASET = "amazon_reviews_multi (Chinese)"
UPSTREAM_TERMS_URL = "https://docs.opendata.aws/amazon-reviews-ml/license.txt"

LABEL_MAP = {
    "negative": "偏消极",
    "neutral": "中性",
    "positive": "偏积极",
}
LABEL_ORDER = ("偏消极", "中性", "偏积极")
EXPECTED_ROWS = 3_000
EXPECTED_ROWS_PER_CLASS = 1_000


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _download(url: str) -> bytes:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "textlab-model-evaluation/1.0"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def _load_verified(
    *,
    path: Path | None,
    url: str,
    expected_bytes: int,
    expected_sha256: str,
    label: str,
) -> bytes:
    payload = path.read_bytes() if path else _download(url)
    if len(payload) != expected_bytes:
        raise ValueError(
            f"{label} size mismatch: expected {expected_bytes}, got {len(payload)}"
        )
    actual_sha256 = _sha256_bytes(payload)
    if actual_sha256 != expected_sha256:
        raise ValueError(
            f"{label} sha256 mismatch: expected {expected_sha256}, got {actual_sha256}"
        )
    return payload


def parse_rows(payload: bytes) -> list[dict[str, str]]:
    text = payload.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if reader.fieldnames != ["text", "label", "source"]:
        raise ValueError(f"unexpected columns: {reader.fieldnames}")

    rows: list[dict[str, str]] = []
    for index, raw in enumerate(reader):
        source_text = (raw.get("text") or "").strip()
        source_label = (raw.get("label") or "").strip()
        source_name = (raw.get("source") or "").strip()
        if not source_text:
            raise ValueError(f"empty text at row {index + 2}")
        if source_label not in LABEL_MAP:
            raise ValueError(f"unsupported label at row {index + 2}: {source_label}")
        if source_name != "amazon_reviews_multi":
            raise ValueError(f"unexpected source at row {index + 2}: {source_name}")
        rows.append(
            {
                "id": f"amazon-zh-test-{index:04d}",
                "text": source_text,
                "label": LABEL_MAP[source_label],
            }
        )

    if len(rows) != EXPECTED_ROWS:
        raise ValueError(f"expected {EXPECTED_ROWS} rows, got {len(rows)}")
    counts = Counter(row["label"] for row in rows)
    if any(counts[label] != EXPECTED_ROWS_PER_CLASS for label in LABEL_ORDER):
        raise ValueError(f"expected balanced classes, got {dict(counts)}")
    return rows


def fetch_verified_rows(test_input: Path | None = None) -> list[dict[str, str]]:
    payload = _load_verified(
        path=test_input,
        url=DATASET_TEST_URL,
        expected_bytes=DATASET_TEST_BYTES,
        expected_sha256=DATASET_TEST_SHA256,
        label="Amazon multilingual Chinese test CSV",
    )
    return parse_rows(payload)


def analyze_duplicates(rows: list[dict[str, str]]) -> dict[str, object]:
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        grouped[row["text"]].append(row)

    duplicate_groups: list[dict[str, object]] = []
    conflicting_hashes: list[str] = []
    affected_rows = 0
    for text, items in grouped.items():
        if len(items) < 2:
            continue
        labels = [item["label"] for item in items]
        conflicting = len(set(labels)) > 1
        digest = _sha256_bytes(text.encode("utf-8"))
        if conflicting:
            conflicting_hashes.append(digest)
            affected_rows += len(items)
        duplicate_groups.append(
            {
                "text_sha256": digest,
                "row_ids": [item["id"] for item in items],
                "labels": labels,
                "conflicting": conflicting,
            }
        )

    duplicate_groups.sort(key=lambda item: str(item["text_sha256"]))
    conflicting_hashes.sort()
    return {
        "unique_texts": len(grouped),
        "duplicate_groups": len(duplicate_groups),
        "duplicate_extra_rows": sum(
            len(item["row_ids"]) - 1 for item in duplicate_groups
        ),
        "conflicting_duplicate_groups": len(conflicting_hashes),
        "rows_in_conflicting_groups": affected_rows,
        "groups": duplicate_groups,
        "conflicting_text_hashes": conflicting_hashes,
    }


def clean_sensitivity_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    duplicates = analyze_duplicates(rows)
    excluded = set(duplicates["conflicting_text_hashes"])
    return [
        row
        for row in rows
        if _sha256_bytes(row["text"].encode("utf-8")) not in excluded
    ]


def serialize_jsonl(rows: list[dict[str, str]]) -> bytes:
    return "".join(
        json.dumps(
            {
                "id": row["id"],
                "text": row["text"],
                "label": row["label"],
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n"
        for row in rows
    ).encode("utf-8")


def _label_counts(rows: list[dict[str, str]]) -> dict[str, int]:
    counts = Counter(row["label"] for row in rows)
    return {label: counts.get(label, 0) for label in LABEL_ORDER}


def _length_stats(rows: list[dict[str, str]]) -> dict[str, float | int]:
    lengths = sorted(len(row["text"]) for row in rows)
    p95_index = min(len(lengths) - 1, max(0, (95 * len(lengths) + 99) // 100 - 1))
    return {
        "min": lengths[0],
        "max": lengths[-1],
        "mean": round(sum(lengths) / len(lengths), 2),
        "p95": lengths[p95_index],
    }


def build_manifest(rows: list[dict[str, str]]) -> dict[str, object]:
    duplicate_audit = analyze_duplicates(rows)
    clean_rows = clean_sensitivity_rows(rows)
    official_payload = serialize_jsonl(rows)
    clean_payload = serialize_jsonl(clean_rows)
    return {
        "dataset_name": DATASET_NAME,
        "repository": DATASET_REPOSITORY,
        "commit": DATASET_COMMIT,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_csv": {
            "url": DATASET_TEST_URL,
            "bytes": DATASET_TEST_BYTES,
            "sha256": DATASET_TEST_SHA256,
        },
        "license": {
            "repository_declared": "Apache-2.0",
            "repository_url": DATASET_LICENSE_URL,
            "repository_bytes": DATASET_LICENSE_BYTES,
            "repository_sha256": DATASET_LICENSE_SHA256,
            "upstream_dataset": UPSTREAM_DATASET,
            "upstream_terms_url": UPSTREAM_TERMS_URL,
            "upstream_terms_note": (
                "The aggregator repository is Apache-2.0, but the upstream "
                "Amazon corpus is limited to academic research and cannot be "
                "resold, republished, or used commercially. The recorded "
                "upstream terms URL returned HTTP 404 when checked on "
                "2026-12-16; the Hugging Face dataset card and TensorFlow "
                "Datasets mirror preserve the same upstream restriction."
            ),
            "usage_note": (
                "Research/portfolio evaluation only. Do not commit raw review "
                "rows to this repository and do not describe results as "
                "commercial-use clearance."
            ),
        },
        "source_label_map": LABEL_MAP,
        "source_rows": len(rows),
        "source_label_counts": _label_counts(rows),
        "text_length_chars": _length_stats(rows),
        "duplicate_audit": {
            key: value
            for key, value in duplicate_audit.items()
            if key != "conflicting_text_hashes"
        },
        "prepared_files": {
            "official": {
                "file": "test.jsonl",
                "rows": len(rows),
                "label_counts": _label_counts(rows),
                "bytes": len(official_payload),
                "sha256": _sha256_bytes(official_payload),
            },
            "clean_sensitivity": {
                "file": "test_clean.jsonl",
                "rows": len(clean_rows),
                "label_counts": _label_counts(clean_rows),
                "bytes": len(clean_payload),
                "sha256": _sha256_bytes(clean_payload),
                "excluded_rows": len(rows) - len(clean_rows),
                "exclusion_reason": (
                    "Sensitivity view only: remove every row whose exact text "
                    "has conflicting labels in the official test split."
                ),
            },
        },
        "reproduction_script": (
            "backend/scripts/prepare_amazon_multilingual_test.py"
        ),
        "notes": [
            "The official view preserves all 3000 rows and row order for comparability with the published split.",
            "The clean sensitivity view is secondary and does not replace the official metrics.",
            "Raw texts are intentionally not committed; the script verifies and recreates both views.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Download, verify, and prepare the Chinese test split of "
            "Multilingual Sentiment Datasets"
        )
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--output-dir", type=Path)
    target.add_argument(
        "--verify-only",
        action="store_true",
        help="Download and verify without writing JSONL files",
    )
    parser.add_argument("--test-input", type=Path, help="local pinned test.csv")
    parser.add_argument(
        "--license-input",
        type=Path,
        help="local pinned aggregator LICENSE file",
    )
    args = parser.parse_args()

    _load_verified(
        path=args.license_input,
        url=DATASET_LICENSE_URL,
        expected_bytes=DATASET_LICENSE_BYTES,
        expected_sha256=DATASET_LICENSE_SHA256,
        label="aggregator LICENSE",
    )
    rows = fetch_verified_rows(args.test_input)
    manifest = build_manifest(rows)

    if not args.verify_only:
        output_dir = args.output_dir.resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "test.jsonl").write_bytes(serialize_jsonl(rows))
        (output_dir / "test_clean.jsonl").write_bytes(
            serialize_jsonl(clean_sensitivity_rows(rows))
        )
        (output_dir / "dataset_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
