

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from uuid import UUID

KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

KEY_INVALID_MESSAGE = "Idempotency-Key must be 16 to 64 characters of letters, digits, '-' and '_'"
KEY_REUSED_MESSAGE = "this Idempotency-Key was already used and cannot register this request"


class IdempotencyKeyInvalidError(ValueError):
    pass


class IdempotencyKeyReusedError(ValueError):
    pass


def checked_key(key: str | None) -> str | None:

    if key is None:
        return None
    if not KEY_PATTERN.fullmatch(key):
        raise IdempotencyKeyInvalidError(KEY_INVALID_MESSAGE)
    return key


def derived_id(prefix: str, group_id: str, user_id: str, key: str, *parts: str) -> str:

    digest = hashlib.sha256(json.dumps([prefix, group_id, user_id, key, *parts]).encode("utf-8")).digest()
    return f"{prefix}-{UUID(bytes=digest[:16], version=5)}"


def manual_row_id(*, group_id: str, user_id: str, key: str) -> str:
    return derived_id("manual", group_id, user_id, key)


def advance_group_id(*, group_id: str, user_id: str, key: str) -> str:
    return derived_id("advance", group_id, user_id, key)


def advance_row_id(*, group_id: str, user_id: str, key: str, member_user_id: str) -> str:
    return derived_id("manual", group_id, user_id, key, "advance-row", member_user_id)


def same_usage_date(stored: datetime, requested: datetime) -> bool:

    return stored.replace(tzinfo=None) == requested.replace(tzinfo=None)


def refuse_reuse() -> None:
    raise IdempotencyKeyReusedError(KEY_REUSED_MESSAGE)
