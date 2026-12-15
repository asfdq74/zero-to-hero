from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date
from typing import Iterable

from pypinyin import Style, lazy_pinyin

REDACTION_POLICY_VERSION = "rules-v1"

_TYPE_LABELS = {
    "secret_token": "密钥/令牌",
    "id_card": "身份证",
    "bank_card": "银行卡",
    "phone": "手机号",
    "email": "邮箱",
}

PLACEHOLDER_RE = re.compile(
    r"\[(?:密钥/令牌|身份证|银行卡|手机号|邮箱)#\d+\]"
)


@dataclass(frozen=True)
class RedactionFinding:
    type: str
    start: int
    end: int


@dataclass(frozen=True)
class RedactionResult:
    text: str
    summary: dict[str, int]
    findings: tuple[RedactionFinding, ...]
    policy_version: str = REDACTION_POLICY_VERSION

    def summary_payload(self) -> dict[str, int]:
        return dict(self.summary)

    def findings_payload(self) -> list[dict[str, int | str]]:
        return [asdict(finding) for finding in self.findings]


_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
    r"(?![A-Za-z0-9.-])"
)
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")
_ID_CARD_RE = re.compile(
    r"(?<!\d)[1-9]\d{5}(?:18|19|20)\d{2}"
    r"(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"
)
_BANK_CARD_RE = re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])")
_SECRET_PATTERNS = (
    re.compile(r"\b(?:sk|rk)-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(
        r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"
    ),
    re.compile(
        r"(?i)\b(?:api[_-]?key|access[_-]?token|secret|token)\s*[:=]\s*"
        r"['\"]?[A-Za-z0-9_./+=-]{12,}['\"]?"
    ),
)

_ID_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_ID_CHECK_CODES = "10X98765432"


def is_valid_id_card(value: str) -> bool:
    if not re.fullmatch(r"[1-9]\d{16}[\dXx]", value):
        return False
    try:
        birth = date(
            int(value[6:10]),
            int(value[10:12]),
            int(value[12:14]),
        )
    except ValueError:
        return False
    if birth > date.today():
        return False
    checksum = sum(int(value[i]) * _ID_WEIGHTS[i] for i in range(17)) % 11
    return value[-1].upper() == _ID_CHECK_CODES[checksum]


def passes_luhn(value: str) -> bool:
    digits = [int(char) for char in value if char.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    checksum = 0
    parity = len(digits) % 2
    for index, digit in enumerate(digits):
        if index % 2 == parity:
            digit *= 2
            if digit > 9:
                digit -= 9
        checksum += digit
    return checksum % 10 == 0


def _iter_matches(patterns: Iterable[re.Pattern[str]], text: str) -> Iterable[re.Match[str]]:
    for pattern in patterns:
        yield from pattern.finditer(text)


def redact_text(text: str) -> RedactionResult:
    candidates: list[tuple[int, int, str]] = []

    for match in _iter_matches(_SECRET_PATTERNS, text):
        candidates.append((match.start(), match.end(), "secret_token"))

    for match in _ID_CARD_RE.finditer(text):
        if is_valid_id_card(match.group(0)):
            candidates.append((match.start(), match.end(), "id_card"))

    for match in _BANK_CARD_RE.finditer(text):
        normalized = re.sub(r"\D", "", match.group(0))
        if passes_luhn(normalized):
            candidates.append((match.start(), match.end(), "bank_card"))

    for match in _PHONE_RE.finditer(text):
        candidates.append((match.start(), match.end(), "phone"))

    for match in _EMAIL_RE.finditer(text):
        candidates.append((match.start(), match.end(), "email"))

    priority = {
        "secret_token": 0,
        "id_card": 1,
        "bank_card": 2,
        "phone": 3,
        "email": 4,
    }
    candidates.sort(key=lambda item: (-(item[1] - item[0]), priority[item[2]], item[0]))

    accepted: list[tuple[int, int, str]] = []
    for start, end, kind in candidates:
        if any(start < existing_end and end > existing_start for existing_start, existing_end, _ in accepted):
            continue
        accepted.append((start, end, kind))
    accepted.sort(key=lambda item: item[0])

    counts = {kind: 0 for kind in _TYPE_LABELS}
    findings: list[RedactionFinding] = []
    chunks: list[str] = []
    cursor = 0
    for start, end, kind in accepted:
        counts[kind] += 1
        chunks.append(text[cursor:start])
        chunks.append(f"[{_TYPE_LABELS[kind]}#{counts[kind]}]")
        findings.append(RedactionFinding(type=kind, start=start, end=end))
        cursor = end
    chunks.append(text[cursor:])

    summary = {kind: count for kind, count in counts.items() if count > 0}
    return RedactionResult(
        text="".join(chunks),
        summary=summary,
        findings=tuple(findings),
    )


def pinyin_for_redacted(text: str) -> str:
    parts: list[str] = []
    cursor = 0
    for match in PLACEHOLDER_RE.finditer(text):
        if match.start() > cursor:
            parts.append(
                " ".join(lazy_pinyin(text[cursor : match.start()], style=Style.TONE))
            )
        parts.append(match.group(0))
        cursor = match.end()
    if cursor < len(text):
        parts.append(" ".join(lazy_pinyin(text[cursor:], style=Style.TONE)))
    return " ".join(part for part in parts if part)


def model_input_for_redacted(text: str) -> str:
    """Remove redaction placeholders before sentiment inference."""
    without_placeholders = PLACEHOLDER_RE.sub(" ", text)
    normalized = re.sub(r"\s+", " ", without_placeholders).strip()
    return normalized or "。"
