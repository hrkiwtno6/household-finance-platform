

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from src.domain.calendar_months import month_text
from src.modules.nl_statement.parser import (
    ALLOWED_PAYMENT_CODE,
    COLUMNS,
    DetailRow,
    format_check,
    FormatCheck,
    FormatError,
    INTEGER,
    LAYOUT_UNCONFIRMED,
    UNCONFIRMED_COLUMNS,
    half_width_digits as _half_width_digits,
)


AMOUNT_MAX = 2_147_483_647
AMOUNT_MIN = -2_147_483_648

USAGE_DATE = re.compile(r"(\d{4})/(\d{2})/(\d{2})")


UNCONFIRMED_PAYMENT_KIND = "1回払い"


PLAIN_DECIMAL = re.compile(r"\d+(?:\.\d+)?")


FORBIDDEN_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


@dataclass(frozen=True)
class RowError:


    line: int
    column: str
    reason: str


@dataclass(frozen=True)
class ValidatedRow:


    line: int
    usage_date: date
    merchant: str
    amount: int
    note: str


@dataclass(frozen=True)
class ValidationOutcome:
    ok: bool
    rows: tuple[ValidatedRow, ...]
    row_errors: tuple[RowError, ...]
    format: FormatCheck

    @property
    def total_amount(self) -> int:
        return sum(row.amount for row in self.rows)

    @property
    def date_range(self) -> tuple[date, date] | None:
        if not self.rows:
            return None
        dates = [row.usage_date for row in self.rows]
        return min(dates), max(dates)

    @property
    def months(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for row in self.rows:
            key = month_text(row.usage_date)
            counts[key] = counts.get(key, 0) + 1
        return counts


def _validate_row(row: DetailRow) -> tuple[ValidatedRow | None, RowError | None]:


    match = USAGE_DATE.fullmatch(row.usage_date_raw)
    if not match:
        return None, RowError(row.line, COLUMNS[0], "YYYY/MM/DD の書式ではない")
    year, month, day = (int(part) for part in match.groups())
    try:
        usage_date = date(year, month, day)
    except ValueError:
        return None, RowError(row.line, COLUMNS[0], "実在しない日付である")


    if not row.merchant:
        return None, RowError(row.line, COLUMNS[1], "店名が空である")


    for column, value in (
        (COLUMNS[1], row.merchant),
        (COLUMNS[6], row.note),
    ):
        if FORBIDDEN_CONTROL.search(value):
            return None, RowError(row.line, column, "保存できない制御文字が入っている")


    amount_text = _half_width_digits(row.amount_raw)
    if not INTEGER.fullmatch(amount_text):


        return None, RowError(row.line, COLUMNS[2], "円の整数として読めない")
    amount = int(amount_text)
    if amount > AMOUNT_MAX or amount < AMOUNT_MIN:
        return None, RowError(row.line, COLUMNS[2], "金額が保存できる範囲を超えている")


    for column, raw in ((COLUMNS[3], row.payment_kind_raw), (COLUMNS[4], row.payment_count_raw)):
        text = _half_width_digits(raw)
        if not INTEGER.fullmatch(text) or int(text) != ALLOWED_PAYMENT_CODE:
            return None, RowError(
                row.line, column, f"{ALLOWED_PAYMENT_CODE} 以外は第1段階では登録できない"
            )


    billed_text = _half_width_digits(row.billed_amount_raw)
    if not INTEGER.fullmatch(billed_text):
        return None, RowError(row.line, COLUMNS[5], "円の整数として読めない")
    if int(billed_text) != amount:
        return None, RowError(row.line, COLUMNS[5], "利用金額と一致しない")

    return (
        ValidatedRow(
            line=row.line,
            usage_date=usage_date,
            merchant=row.merchant,
            amount=amount,
            note=row.note,
        ),
        None,
    )


def _validate_unconfirmed_row(row: DetailRow) -> tuple[ValidatedRow | None, RowError | None]:


    columns = UNCONFIRMED_COLUMNS

    match = USAGE_DATE.fullmatch(row.usage_date_raw)
    if not match:
        return None, RowError(row.line, columns[0], "YYYY/M/D の書式ではない")
    year, month, day = (int(part) for part in match.groups())
    try:
        usage_date = date(year, month, day)
    except ValueError:
        return None, RowError(row.line, columns[0], "実在しない日付である")

    if not row.merchant:
        return None, RowError(row.line, columns[1], "店名が空である")
    if FORBIDDEN_CONTROL.search(row.merchant):
        return None, RowError(row.line, columns[1], "保存できない制御文字が入っている")

    amount_text = _half_width_digits(row.amount_raw)
    if not INTEGER.fullmatch(amount_text):
        return None, RowError(row.line, columns[6], "円の整数として読めない")
    amount = int(amount_text)
    if amount > AMOUNT_MAX or amount < AMOUNT_MIN:
        return None, RowError(row.line, columns[6], "金額が保存できる範囲を超えている")


    if _half_width_digits(row.payment_kind_raw) != UNCONFIRMED_PAYMENT_KIND or row.reserved_raw:
        return None, RowError(row.line, columns[3], "1 回払い以外は登録できない")

    billed_text = _half_width_digits(row.billed_amount_raw)
    if billed_text:
        if not INTEGER.fullmatch(billed_text):
            return None, RowError(row.line, columns[7], "円の整数として読めない")
        if int(billed_text) != amount:
            return None, RowError(row.line, columns[7], "利用金額と一致しない")
    else:


        foreign_text = _half_width_digits(row.foreign_amount_raw)
        rate_text = _half_width_digits(row.exchange_rate_raw)
        if not PLAIN_DECIMAL.fullmatch(foreign_text):
            return None, RowError(row.line, columns[9], "支払金額が空で、現地通貨額も数として読めない")
        if not PLAIN_DECIMAL.fullmatch(rate_text):
            return None, RowError(row.line, columns[11], "支払金額が空で、換算レートも数として読めない")
        if abs(abs(Decimal(amount)) - Decimal(foreign_text) * Decimal(rate_text)) >= 1:
            return None, RowError(row.line, columns[6], "現地通貨額と換算レートから導いた額と一致しない")

    return (
        ValidatedRow(line=row.line, usage_date=usage_date, merchant=row.merchant, amount=amount, note=""),
        None,
    )


def validate_statement(content: bytes) -> ValidationOutcome:


    return validate_checked(format_check(content))


def validate_checked(checked: FormatCheck) -> ValidationOutcome:


    validate = _validate_unconfirmed_row if checked.layout == LAYOUT_UNCONFIRMED else _validate_row

    rows: list[ValidatedRow] = []
    row_errors: list[RowError] = []
    for row in checked.rows:
        validated, error = validate(row)
        if validated is not None:
            rows.append(validated)
        if error is not None:
            row_errors.append(error)

    ok = not row_errors
    return ValidationOutcome(
        ok=ok,


        rows=tuple(rows) if ok else (),
        row_errors=tuple(row_errors),
        format=checked,
    )


ROW_PROBLEMS_SHOWN = 5


def row_check_summary(outcome: ValidationOutcome) -> str:


    if outcome.ok:
        return "すべての行が登録できる"
    shown = "、".join(
        f"{error.line} 行目 {error.column}（{error.reason}）" for error in outcome.row_errors[:ROW_PROBLEMS_SHOWN]
    )
    more = len(outcome.row_errors) - ROW_PROBLEMS_SHOWN
    return f"登録できない行が {len(outcome.row_errors)} 件: {shown}" + (f"、ほか {more} 件" if more > 0 else "")


__all__ = [
    "ALLOWED_PAYMENT_CODE",
    "AMOUNT_MAX",
    "FormatError",
    "RowError",
    "ValidatedRow",
    "ValidationOutcome",
    "format_check",
    "validate_statement",
]
