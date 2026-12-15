from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TEXT_MAX_CHARS = 1000
BATCH_MAX_ITEMS = 50
BATCH_MAX_CHARS = 20_000
ALLOWED_LABELS = {"偏积极", "中性", "偏消极"}


class BatchItemInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    client_ref: str | None = Field(
        default=None,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    text: str = Field(min_length=1, max_length=TEXT_MAX_CHARS)

    @field_validator("text")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("text must not be blank")
        return value


class JobCreateRequest(BaseModel):
    idempotency_key: str = Field(
        min_length=16,
        max_length=128,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    items: list[BatchItemInput] = Field(min_length=1, max_length=BATCH_MAX_ITEMS)

    @model_validator(mode="after")
    def validate_total_size(self) -> "JobCreateRequest":
        if sum(len(item.text) for item in self.items) > BATCH_MAX_CHARS:
            raise ValueError("total text length exceeds batch limit")
        return self


class RedactionPreviewRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    text: str = Field(min_length=1, max_length=TEXT_MAX_CHARS)


class RedactionFindingOut(BaseModel):
    type: str
    start: int
    end: int


class RedactionPreviewResponse(BaseModel):
    masked_text: str
    pii_summary: dict[str, int]
    findings: list[RedactionFindingOut]
    policy_version: str


class JobItemOut(BaseModel):
    id: UUID
    position: int
    client_ref: str | None
    status: str
    text: str
    pii_summary: dict[str, int]
    redaction_policy: str
    source_length: int
    score: float | None
    label: str | None
    pinyin: str | None
    model_version: str | None
    error_code: str | None
    attempts: int
    created_at: datetime
    finished_at: datetime | None


class JobSummaryOut(BaseModel):
    id: UUID
    status: str
    total_items: int
    queued_items: int
    processing_items: int
    succeeded_items: int
    failed_items: int
    canceled_items: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class JobDetailOut(JobSummaryOut):
    items: list[JobItemOut]


class JobListResponse(BaseModel):
    items: list[JobSummaryOut]


class HistoryListResponse(BaseModel):
    items: list[JobItemOut]
    next_cursor: str | None


class FeedbackRequest(BaseModel):
    is_correct: bool
    corrected_label: str | None = Field(default=None, max_length=16)

    @model_validator(mode="after")
    def validate_corrected_label(self) -> "FeedbackRequest":
        if self.is_correct and self.corrected_label is not None:
            raise ValueError("corrected_label is only valid when is_correct is false")
        if not self.is_correct and self.corrected_label not in ALLOWED_LABELS:
            raise ValueError("corrected_label is required when is_correct is false")
        return self


class FeedbackOut(BaseModel):
    item_id: UUID
    is_correct: bool
    corrected_label: str | None
    updated_at: datetime


class LabelCounts(BaseModel):
    positive: int = 0
    neutral: int = 0
    negative: int = 0


class TrendPoint(BaseModel):
    day: str
    count: int
    positive: int
    neutral: int
    negative: int


class DashboardResponse(BaseModel):
    total: int
    labels: LabelCounts
    trend: list[TrendPoint]
    representative_high: list[JobItemOut]
    representative_low: list[JobItemOut]
    feedback_correct: int
    feedback_total: int


class ModelVersionOut(BaseModel):
    version: str
    display_name: str
    backend: str
    active: bool
    artifact_sha256: str | None
    metrics: dict[str, object]
    created_at: datetime | None


class ModelsResponse(BaseModel):
    active_version: str
    versions: list[ModelVersionOut]
    feedback_correct: int
    feedback_total: int


class ErrorResponse(BaseModel):
    code: str
    message: str
    request_id: str | None = None
