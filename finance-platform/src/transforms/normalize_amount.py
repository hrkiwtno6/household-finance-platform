

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation


AMOUNT = re.compile(r"[-+]?\d+(?:\.\d+)?")


def normalize_amount(value: str) -> Decimal:
    cleaned = (
        value.replace(",", "")
        .replace("円", "")
        .replace("¥", "")
        .replace("￥", "")
        .strip()
    )
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = f"-{cleaned[1:-1]}"
    if not AMOUNT.fullmatch(cleaned):

        raise ValueError(f"invalid amount: {value}")
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:


        raise ValueError(f"invalid amount: {value}") from exc
