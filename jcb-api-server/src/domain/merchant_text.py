

from __future__ import annotations

import re

MAX_MERCHANT_LENGTH = 100
CONTROL_CHARACTER_PATTERN = re.compile(r"[\x00-\x1f\x7f]")


def validated_merchant(value: str) -> str:


    if not isinstance(value, str):
        raise ValueError("merchant must be a string")
    normalized = value.strip()
    if not normalized:
        raise ValueError("merchant must not be blank")
    if CONTROL_CHARACTER_PATTERN.search(normalized):
        raise ValueError("merchant must not contain control characters")
    return normalized
