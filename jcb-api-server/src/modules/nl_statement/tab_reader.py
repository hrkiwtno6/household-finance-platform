

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from src.modules.nl_statement.parser import (
    COLUMNS,
    ENCODINGS,
    MAX_FIELD_CHARS,
    ColumnCountError,
    EmptyFileError,
    FieldTooLongError,
    FormatError,
    TooManyRowsError,
    UndecodableError,
)


MAX_ROWS = 1_000


MAX_MERCHANT_CHARS = 100


MAX_AMOUNT = 999_999


USAGE_DATE = re.compile(r"([0-9]{4})/([0-9]{1,2})/([0-9]{1,2})")
AMOUNT = re.compile(r"[0-9]+")


FORBIDDEN = re.compile(r"[\x00-\x1f\x7f\x85\u2028\u2029]")

DATE_COLUMN, MERCHANT_COLUMN, AMOUNT_COLUMN = COLUMNS[0], COLUMNS[1], COLUMNS[2]


class NotTabSeparatedError(FormatError):

    code = "statement_not_tab_separated"


class RowsInvalidError(FormatError):

    code = "statement_rows_invalid"


@dataclass(frozen=True)
class AddedRow:


    line: int
    ordinal: int
    day: date
    merchant: str
    amount: int
    cells: tuple[str, ...]


def _decode(content: bytes) -> str:
    for encoding in ENCODINGS:
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise UndecodableError("許可されたエンコーディング（UTF-8 / CP932）のどれでも読めないバイト列がある")


def _lines(text: str) -> list[tuple[int, str]]:


    lines = []
    for index, raw in enumerate(text.split("\n"), start=1):
        line = raw[:-1] if raw.endswith("\r") else raw
        if line:
            lines.append((index, line))
    return lines


def _cells(line_number: int, line: str) -> list[str]:
    if "\t" not in line:
        if "," in line:
            raise NotTabSeparatedError("タブを含まずカンマを含む行", line=line_number)
        raise ColumnCountError("列が 1 つしかない行", line=line_number)
    cells = line.split("\t")
    if len(cells) == len(COLUMNS) + 1 and cells[-1] == "":
        cells = cells[:-1]
    if len(cells) != len(COLUMNS):
        raise ColumnCountError(f"{len(cells)} 列の行", line=line_number)
    return cells


def _check_cells(line_number: int, cells: list[str]) -> None:
    for column, cell in zip(COLUMNS, cells):
        if len(cell) > MAX_FIELD_CHARS:
            raise FieldTooLongError(
                f"1 項目の上限 {MAX_FIELD_CHARS} 文字を超えている", line=line_number, column=column
            )
    for column, cell in zip(COLUMNS, cells):
        if FORBIDDEN.search(cell):
            raise RowsInvalidError("制御文字を含む", line=line_number, column=column)


def _usage_day(line_number: int, cell: str) -> date:
    match = USAGE_DATE.fullmatch(cell)
    if match is None:
        raise RowsInvalidError("利用日の形が違う", line=line_number, column=DATE_COLUMN)
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        raise RowsInvalidError("実在しない利用日", line=line_number, column=DATE_COLUMN) from None


def _merchant(line_number: int, cell: str) -> str:
    merchant = cell.strip()
    if not merchant or len(merchant) > MAX_MERCHANT_CHARS:
        raise RowsInvalidError("店名が空か長すぎる", line=line_number, column=MERCHANT_COLUMN)
    return merchant


def _amount(line_number: int, cell: str) -> int:
    if AMOUNT.fullmatch(cell) is None:
        raise RowsInvalidError("利用金額が正の整数でない", line=line_number, column=AMOUNT_COLUMN)
    amount = int(cell)
    if not 1 <= amount <= MAX_AMOUNT:
        raise RowsInvalidError("利用金額が範囲の外", line=line_number, column=AMOUNT_COLUMN)
    return amount


def read_added_rows(content: bytes) -> list[AddedRow]:


    lines = _lines(_decode(content))
    if not lines:
        raise EmptyFileError("明細行が無い")
    if len(lines) > MAX_ROWS:
        raise TooManyRowsError(f"明細行が上限 {MAX_ROWS} 行を超えている")
    rows = []
    for ordinal, (line_number, line) in enumerate(lines, start=1):
        cells = _cells(line_number, line)
        _check_cells(line_number, cells)
        rows.append(
            AddedRow(
                line=line_number,
                ordinal=ordinal,
                day=_usage_day(line_number, cells[0]),
                merchant=_merchant(line_number, cells[1]),
                amount=_amount(line_number, cells[2]),
                cells=tuple(cells),
            )
        )
    return rows
