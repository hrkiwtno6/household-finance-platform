

from __future__ import annotations

import base64
import binascii
import re

LIMIT_BYTES = 64 * 1024
PREFIX = re.compile(r"data:image/(jpeg|png|webp);base64,")


MAX_CHARS = len("data:image/jpeg;base64,") + 4 * ((LIMIT_BYTES + 2) // 3)
_BASE64 = re.compile(r"[A-Za-z0-9+/]*={0,2}")


def _has_signature(kind: str, raw: bytes) -> bool:
    if kind == "jpeg":
        return raw.startswith(b"\xff\xd8\xff")
    if kind == "png":
        return raw.startswith(b"\x89PNG\r\n\x1a\n")
    return len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"


def accepts(value: object) -> bool:
    if value is None:
        return True
    if not isinstance(value, str) or len(value) > MAX_CHARS:
        return False
    found = PREFIX.match(value)
    if found is None:
        return False
    payload = value[found.end():]
    if len(payload) % 4 or not _BASE64.fullmatch(payload):
        return False
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        return False
    return len(raw) <= LIMIT_BYTES and _has_signature(found.group(1), raw)


def readable(value: str | None) -> str | None:
    return value if accepts(value) else None


def bounded_avatar(column: str) -> str:


    return (
        f"CASE WHEN {column} ~ '^data:image/(jpeg|png|webp);base64,' "
        f"AND length({column}) <= {MAX_CHARS} THEN {column} END"
    )
