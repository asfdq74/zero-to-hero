from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import random
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]

DATASET_NAME = "CCSD: Colloquial Chinese Sentiment Dataset"
DATASET_REPOSITORY = "https://github.com/Xu-913/CCSD"
DATASET_COMMIT = "f6318214d20f88f8e60636d822abc8107ab5e3a8"
DATASET_CSV_URL = (
    f"https://raw.githubusercontent.com/Xu-913/CCSD/{DATASET_COMMIT}/ccsd_v1.csv"
)
DATASET_LICENSE_URL = (
    f"https://raw.githubusercontent.com/Xu-913/CCSD/{DATASET_COMMIT}/LICENSE"
)
DATASET_CSV_SHA256 = "37acf0a58ba04387fdbfac4d6d69244f3757e0635487481953d2a264287f047c"
DATASET_LICENSE_SHA256 = (
    "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4"
)
DATASET_CSV_BYTES = 692_546
DATASET_LICENSE_BYTES = 11_357

LABEL_MAP = {"0": "偏积极", "1": "中性", "2": "偏消极"}
LABEL_ORDER = ("偏消极", "中性", "偏积极")


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _read_bytes(path: Path) -> bytes:
    return path.read_bytes()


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
    expected_sha256: str,
    expected_bytes: int,
    label: str,
    download_path: Path | None = None,
) -> bytes:
    payload = _read_bytes(path) if path else _download(url)
    if len(payload) != expected_bytes:
        raise ValueError(
            f"{label} size mismatch: expected {expected_bytes}, got {len(payload)}"
        )
    actual_sha256 = _sha256_bytes(payload)
    if actual_sha256 != expected_sha256:
        raise ValueError(
            f"{label} sha256 mismatch: expected {expected_sha256}, got {actual_sha256}"
        )
    if download_path is not None:
        download_path.parent.mkdir(parents=True, exist_ok=True)
        download_path.write_bytes(payload)
    return payload


def _parse_rows(payload: bytes) -> list[dict[str, str]]:
    text = payload.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if reader.fieldnames != ["text", "label"]:
        raise ValueError(f"unexpected columns: {reader.fieldnames}")
    rows: list[dict[str, str]] = []
    for index, raw in enumerate(reader):
        source_text = (raw.get("text") or "").strip()
        source_label = (raw.get("label") or "").strip()
        if not source_text or source_label not in LABEL_MAP:
            raise ValueError(f"invalid row {index + 2}")
        rows.append(
            {
                "id": f"ccsd-{index:05d}",
                "text": source_text,
                "label": LABEL_MAP[source_label],
            }
        )
    if len(rows) != 6000:
        raise ValueError(f"expected 6000 rows, got {len(rows)}")
    counts = Counter(row["label"] for row in rows)
    if any(counts[label] != 2000 for label in LABEL_ORDER):
        raise ValueError(f"expected balanced classes, got {dict(counts)}")
    unique_texts = {row["text"] for row in rows}
    if len(unique_texts) != len(rows):
        raise ValueError("exact duplicate texts detected in source dataset")
    return rows


def _split_rows(
    rows: list[dict[str, str]],
    *,
    seed: int,
    train_ratio: float,
    valid_ratio: float,
) -> dict[str, list[dict[str, str]]]:
    if not (0 < train_ratio < 1 and 0 < valid_ratio < 1 - train_ratio):
        raise ValueError("invalid split ratios")
    by_label: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        by_label[row["label"]].append(row)
    rng = random.Random(seed)
    splits: dict[str, list[dict[str, str]]] = {
        "train": [],
        "valid": [],
        "test": [],
    }
    for label in LABEL_ORDER:
        items = list(by_label[label])
        rng.shuffle(items)
        total = len(items)
        train_end = int(total * train_ratio)
        valid_end = train_end + int(total * valid_ratio)
        splits["train"].extend(items[:train_end])
        splits["valid"].extend(items[train_end:valid_end])
        splits["test"].extend(items[valid_end:])
    for name in ("train", "valid", "test"):
        rng.shuffle(splits[name])
    return splits


def _write_jsonl(path: Path, rows: list[dict[str, str]]) -> str:
    body = "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        for row in rows
    ).encode("utf-8")
    path.write_bytes(body)
    return _sha256_bytes(body)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download, verify, and split the CCSD three-class dataset"
    )
    parser.add_argument("--input", type=Path, help="local ccsd_v1.csv")
    parser.add_argument(
        "--license-input",
        type=Path,
        help="local Apache-2.0 LICENSE file",
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--train-ratio", type=float, default=0.70)
    parser.add_argument("--valid-ratio", type=float, default=0.15)
    args = parser.parse_args()

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "ccsd_v1.csv"
    license_path = output_dir / "LICENSE-CCSD.txt"

    csv_payload = _load_verified(
        path=args.input,
        url=DATASET_CSV_URL,
        expected_sha256=DATASET_CSV_SHA256,
        expected_bytes=DATASET_CSV_BYTES,
        label="CCSD CSV",
        download_path=None if args.input else csv_path,
    )
    _load_verified(
        path=args.license_input,
        url=DATASET_LICENSE_URL,
        expected_sha256=DATASET_LICENSE_SHA256,
        expected_bytes=DATASET_LICENSE_BYTES,
        label="CCSD LICENSE",
        download_path=None if args.license_input else license_path,
    )

    rows = _parse_rows(csv_payload)
    splits = _split_rows(
        rows,
        seed=args.seed,
        train_ratio=args.train_ratio,
        valid_ratio=args.valid_ratio,
    )
    split_manifest: dict[str, object] = {}
    for name, items in splits.items():
        path = output_dir / f"{name}.jsonl"
        digest = _write_jsonl(path, items)
        counts = Counter(row["label"] for row in items)
        split_manifest[name] = {
            "rows": len(items),
            "label_counts": {
                label: counts.get(label, 0) for label in LABEL_ORDER
            },
            "sha256": digest,
        }

    manifest = {
        "dataset_name": DATASET_NAME,
        "repository": DATASET_REPOSITORY,
        "commit": DATASET_COMMIT,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_csv": {
            "url": DATASET_CSV_URL,
            "file": "ccsd_v1.csv",
            "bytes": DATASET_CSV_BYTES,
            "sha256": DATASET_CSV_SHA256,
        },
        "license": {
            "declared_in_repository": "Apache-2.0",
            "url": DATASET_LICENSE_URL,
            "file": "LICENSE-CCSD.txt",
            "bytes": DATASET_LICENSE_BYTES,
            "sha256": DATASET_LICENSE_SHA256,
            "usage_note": (
                "Repository LICENSE is Apache-2.0; README also states the "
                "dataset is released for research purposes. Use for evaluation "
                "only and do not redistribute raw rows in this repository."
            ),
        },
        "source_label_map": LABEL_MAP,
        "source_rows": len(rows),
        "source_label_counts": dict(Counter(row["label"] for row in rows)),
        "exact_duplicate_texts": 0,
        "split_policy": {
            "type": "stratified_by_label",
            "seed": args.seed,
            "train_ratio": args.train_ratio,
            "valid_ratio": args.valid_ratio,
            "test_ratio": round(1 - args.train_ratio - args.valid_ratio, 4),
            "row_order_policy": "deterministic shuffle after class slicing",
        },
        "splits": split_manifest,
    }
    manifest_path = output_dir / "dataset_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
