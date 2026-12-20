from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

# 符号は省略可、整数部は 1 桁以上、小数部は省略可。指数部は無い。
# `Decimal` が受ける `NaN` / `Infinity` / `1E5` はここを通れない。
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
        raise ValueError("invalid amount")
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        # ここへは来ないはずだが、`Decimal` の受け入れ範囲が上の正規表現より狭い場合
        # （極端な桁数など）に備えて残す。黙って別の値になるより例外のほうがよい。
        raise ValueError("invalid amount") from exc
