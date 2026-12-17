from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_ROOT = BACKEND_ROOT / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        name, SCRIPTS_ROOT / f"{name}.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


prepare = _load("prepare_model_training_data")
evaluate_models = _load("evaluate_models")


def test_clean_amazon_training_rows_removes_conflicts_and_duplicates():
    rows = [
        {"text": "很好", "label": "偏积极"},
        {"text": "很好", "label": "偏积极"},
        {"text": "一般", "label": "中性"},
        {"text": "一般", "label": "偏消极"},
        {"text": "很差", "label": "偏消极"},
    ]
    cleaned, audit = prepare.clean_amazon_training_rows(rows)
    assert [row["text"] for row in cleaned] == ["很好", "很差"]
    assert audit == {
        "input_rows": 5,
        "output_rows": 2,
        "excluded_conflicting_rows": 2,
        "duplicate_rows_removed": 1,
    }


def test_clean_amazon_validation_removes_training_overlap():
    rows = [
        {"text": "服务很好", "label": "偏积极"},
        {"text": "还可以", "label": "中性"},
        {"text": "糟糕", "label": "偏消极"},
        {"text": "普通", "label": "中性"},
        {"text": "普通", "label": "偏积极"},
    ]
    cleaned, audit = prepare.clean_amazon_validation_rows(
        rows, {"服务很好"}
    )
    assert [row["text"] for row in cleaned] == ["还可以", "糟糕"]
    assert audit["excluded_train_overlap_rows"] == 1
    assert audit["excluded_conflicting_rows"] == 2


def test_build_tcm_splits_removes_conflicts_and_groups_products():
    raw = []
    for product in range(12):
        for index, label in enumerate(("偏消极", "中性", "偏积极")):
            raw.append(
                (f"商品{product}评论{index}", label, str(product))
            )
    raw.append(("冲突文本", "偏积极", "0"))
    raw.append(("冲突文本", "中性", "1"))
    raw.append(("商品0评论1", "中性", "1"))

    splits, audit = prepare.build_tcm_splits(raw, seed=42)
    texts = {
        name: {row["text"] for row in rows} for name, rows in splits.items()
    }
    assert "冲突文本" not in set().union(*texts.values())
    assert sum(len(values) for values in texts.values()) == 36
    assert not (texts["train"] & texts["valid"])
    assert not (texts["train"] & texts["test"])
    assert not (texts["valid"] & texts["test"])
    assert audit["excluded_conflicting_rows"] == 2
    assert audit["deduplicated_rows"] == 36


def test_evaluate_jsonl_reader_handles_unicode_line_separator(tmp_path: Path):
    path = tmp_path / "dataset.jsonl"
    payload = {
        "id": "unicode-1",
        "text": "第一行\u2028第二行",
        "label": "中性",
    }
    path.write_text(
        json_line(payload) + "\n", encoding="utf-8", newline=""
    )
    rows = evaluate_models._read_jsonl(path)
    assert rows == [("第一行\u2028第二行", "中性")]


def json_line(payload: dict[str, str]) -> str:
    import json

    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
