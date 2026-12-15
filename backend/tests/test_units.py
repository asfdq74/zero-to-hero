from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from textlab.config import Settings
from textlab.models.base import ModelInfo
from textlab.models.char_nb import CharNgramNaiveBayes
from textlab.redaction import (
    is_valid_id_card,
    model_input_for_redacted,
    passes_luhn,
    pinyin_for_redacted,
    redact_text,
)

WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
CHECK_CODES = "10X98765432"


def _valid_id(prefix17: str) -> str:
    return prefix17 + CHECK_CODES[
        sum(int(prefix17[index]) * WEIGHTS[index] for index in range(17)) % 11
    ]


def test_redaction_masks_supported_pii_and_never_leaks_values():
    raw = "联系 13800138000，邮箱 demo@example.com，卡 4111111111111111。"
    result = redact_text(raw)
    assert "[手机号#1]" in result.text
    assert "[邮箱#1]" in result.text
    assert "[银行卡#1]" in result.text
    assert "13800138000" not in result.text
    assert "demo@example.com" not in result.text
    assert "4111111111111111" not in result.text
    assert result.summary == {"bank_card": 1, "phone": 1, "email": 1}


def test_id_card_checksum_and_luhn_validation():
    valid_id = _valid_id("11010519491231002")
    assert is_valid_id_card(valid_id)
    assert not is_valid_id_card(valid_id[:-1] + "0")
    assert passes_luhn("4111111111111111")
    assert not passes_luhn("4111111111111112")
    result = redact_text(f"身份证 {valid_id}")
    assert result.text == "身份证 [身份证#1]"
    assert result.summary == {"id_card": 1}


def test_secret_and_placeholder_pinyin():
    raw = "token=abcdefghijklmnop1234 和电话 13900139000"
    result = redact_text(raw)
    assert "[密钥/令牌#1]" in result.text
    assert "[手机号#1]" in result.text
    assert "abcdefghijklmnop" not in result.text
    pinyin = pinyin_for_redacted("你好[手机号#1]世界")
    assert pinyin.startswith("nǐ hǎo [手机号#1]")
    assert "shì jiè" in pinyin


def test_model_input_ignores_redaction_placeholders():
    assert model_input_for_redacted("联系 [手机号#1]，我很满意。") == "联系 ，我很满意。"
    assert model_input_for_redacted("[邮箱#1]") == "。"


def test_settings_does_not_crash_without_allowed_origins():
    settings = Settings.from_env(
        environ={"DATABASE_URL": "postgresql://example/test"}
    )
    assert settings.allowed_origins == ("http://localhost:3000",)
    assert settings.cookie_name == "__Host-textlab_session"


def test_char_ngram_model_trains_and_predicts_without_external_dependency(
    tmp_path: Path,
):
    samples = [
        ("非常满意，服务很好", "偏积极"),
        ("体验糟糕，非常失望", "偏消极"),
        ("整体一般，符合预期", "中性"),
    ]
    artifact = tmp_path / "model.json"
    model = CharNgramNaiveBayes.train(
        samples,
        ModelInfo(
            version="char-nb-test",
            display_name="test",
            backend="char_nb",
            active=False,
            metrics={},
        ),
        artifact,
        alpha=0.2,
        ngram_range=(1, 2),
    )
    prediction = model.predict("服务很满意")
    assert 0.0 <= prediction.score <= 1.0
    assert prediction.label in {"偏积极", "中性", "偏消极"}
    payload = json.loads(artifact.read_text(encoding="utf-8"))
    assert payload["total_docs"] == 3
    assert payload["format_version"] == 2
    assert payload["alpha"] == 0.2
    assert payload["ngram_range"] == [1, 2]
    assert model.info.artifact_sha256
    assert math.isfinite(prediction.score)


def test_char_ngram_rejects_tampered_artifact(tmp_path: Path):
    artifact = tmp_path / "model.json"
    artifact.write_text('{"tampered": true}', encoding="utf-8")
    model = CharNgramNaiveBayes(
        ModelInfo(
            version="tampered",
            display_name="tampered",
            backend="char_nb",
            artifact_sha256="0" * 64,
            active=False,
            metrics={},
        ),
        artifact,
    )
    with pytest.raises(ValueError, match="checksum mismatch"):
        model.load()
