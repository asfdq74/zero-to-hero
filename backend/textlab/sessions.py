from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4


@dataclass(frozen=True)
class SessionContext:
    session_id: UUID
    raw_token: str | None
    expires_at: datetime


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def build_session_context(
    *,
    token: str | None = None,
    ttl_days: int = 30,
    now: datetime | None = None,
) -> tuple[SessionContext, str]:
    issued_at = now or utcnow()
    raw_token = token or new_session_token()
    return (
        SessionContext(
            session_id=uuid4(),
            raw_token=raw_token,
            expires_at=issued_at + timedelta(days=ttl_days),
        ),
        raw_token,
    )
