from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from textlab.models.base import LABELS, ModelInfo
from textlab.models.char_nb import CharNgramNaiveBayes


def _read_jsonl(path: Path) -> list[tuple[str, str]]:
    samples: list[tuple[str, str]] = []
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        record = json.loads(line)
        text = str(record["text"]).strip()
        label = str(record["label"])
        if not text or label not in LABELS:
            raise ValueError(f"invalid sample at line {line_number}")
        samples.append((text, label))
    if not samples:
        raise ValueError("dataset is empty")
    return samples


def main() -> None:
    parser = argparse.ArgumentParser(description="Train lightweight char n-gram model")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--version", default="char-nb-smoke-v1")
    parser.add_argument("--name", default="轻量字符 N-gram 朴素贝叶斯")
    parser.add_argument("--alpha", type=float, default=0.2)
    parser.add_argument("--min-ngram", type=int, default=1)
    parser.add_argument("--max-ngram", type=int, default=3)
    parser.add_argument(
        "--extra-input",
        type=Path,
        action="append",
        default=[],
        help="optional additional JSONL dataset; may be repeated",
    )
    parser.add_argument(
        "--extra-weight",
        type=int,
        default=1,
        help="integer repeat count for each extra dataset",
    )
    args = parser.parse_args()
    if args.extra_weight < 1:
        parser.error("--extra-weight must be at least 1")

    samples = _read_jsonl(args.input)
    extra_samples = 0
    for extra_path in args.extra_input:
        extra_rows = _read_jsonl(extra_path)
        extra_samples += len(extra_rows) * args.extra_weight
        samples.extend(extra_rows * args.extra_weight)
    info = ModelInfo(
        version=args.version,
        display_name=args.name,
        backend="char_nb",
        active=False,
        metrics={},
    )
    model = CharNgramNaiveBayes.train(
        samples,
        info,
        args.output,
        alpha=args.alpha,
        ngram_range=(args.min_ngram, args.max_ngram),
    )
    print(
        json.dumps(
            {
                "version": model.info.version,
                "samples": len(samples),
                "extra_samples": extra_samples,
                "extra_weight": args.extra_weight,
                "alpha": args.alpha,
                "ngram_range": [args.min_ngram, args.max_ngram],
                "artifact": str(args.output),
                "artifact_sha256": model.info.artifact_sha256,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
