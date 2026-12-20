

from __future__ import annotations

import csv
import io
import re
import unicodedata
from dataclasses import dataclass, field


MAX_BYTES = 4 * 1024 * 1024


MAX_ROWS = 10_000


MAX_NON_DETAIL_RECORDS = 4


MAX_RECORDS = MAX_ROWS + MAX_NON_DETAIL_RECORDS


MAX_FIELD_CHARS = 512


ENCODINGS = ("utf-8-sig", "cp932")


COLUMNS = (
    "利用日",
    "利用店名",
    "利用金額",
    "支払区分",
    "支払回数",
    "請求金額",
    "利用店補足",
)


CARD_INFO_COLUMNS = 3
MASKED_CARD_NUMBER = re.compile(r"[\d*]{4}-[\d*]{4}-[\d*]{4}-[\d*]{4}")


LAYOUT_CONFIRMED = "confirmed"
LAYOUT_UNCONFIRMED = "unconfirmed"


UNCONFIRMED_COLUMNS = (
    "利用日",
    "利用店名",
    "利用者",
    "支払区分",
    "（空欄）",
    "支払月",
    "利用金額",
    "支払金額",
    "（空欄）",
    "現地通貨額",
    "通貨",
    "換算レート",
    "換算日",
)


UNCONFIRMED_PARSER_VERSION = "nl_statement_unconfirmed_1"


DECLARED_PAYMENT_MONTH = re.compile(r"'([0-9]{2})/([0-9]{2})")


UNPADDED_USAGE_DATE = re.compile(r"(\d{4})/(\d{1,2})/(\d{1,2})")


ALLOWED_PAYMENT_CODE = 1


INTEGER = re.compile(r"-?\d+")


def half_width_digits(value: str) -> str:


    return unicodedata.normalize("NFKC", value)


class FormatError(Exception):


    code = "statement_unreadable"

    def __init__(self, message: str, *, line: int | None = None, column: str | None = None) -> None:
        super().__init__(message)
        self.line = line
        self.column = column


class EmptyFileError(FormatError):

    code = "statement_empty"


class UndecodableError(FormatError):

    code = "statement_undecodable"


class UnparsableCsvError(FormatError):

    code = "statement_unparsable"


class CardInfoLineError(FormatError):

    code = "statement_card_line"


class NoDetailRowsError(FormatError):

    code = "statement_no_rows"


class ColumnCountError(FormatError):

    code = "statement_column_count"


class TooManyRowsError(FormatError):

    code = "statement_too_many_rows"


class FieldTooLongError(FormatError):

    code = "statement_field_too_long"


class TooLargeError(FormatError):

    code = "statement_too_large"


class AmbiguousRowError(FormatError):


    code = "statement_row_ambiguous"


class PaymentMonthColumnError(FormatError):


    code = "statement_payment_month_column"


class LayoutNotAcceptedError(FormatError):
    pass


class MixedMonthsError(FormatError):


    code = "statement_months_mixed"

    def __init__(self, months: dict[str, int]) -> None:
        super().__init__(f"明細行の利用月が {len(months)} つある")
        self.months = dict(months)


KNOWN_COLUMNS = frozenset(COLUMNS) | frozenset(UNCONFIRMED_COLUMNS)


def refusal_position(exc: BaseException) -> tuple[int | None, str | None]:


    line = getattr(exc, "line", None)
    column = getattr(exc, "column", None)
    shown_line = line if isinstance(line, int) and not isinstance(line, bool) and line >= 1 else None
    shown_column = column if isinstance(column, str) and column in KNOWN_COLUMNS else None
    return shown_line, shown_column


@dataclass(frozen=True)
class DetailRow:


    line: int
    usage_date_raw: str
    merchant: str
    amount_raw: str
    payment_kind_raw: str
    payment_count_raw: str
    billed_amount_raw: str
    note: str


    reserved_raw: str = ""

    foreign_amount_raw: str = ""
    exchange_rate_raw: str = ""


@dataclass(frozen=True)
class CardInfo:
    holder: str
    masked_number: str
    card_name: str


@dataclass(frozen=True)
class FormatCheck:


    ok: bool
    rows: tuple[DetailRow, ...]

    card_info: CardInfo | None
    encoding: str
    byte_count: int
    excluded_lines: int
    checks: tuple[tuple[str, str], ...]
    errors: tuple[str, ...] = field(default=())


    usage_month: str | None = None
    layout: str = LAYOUT_CONFIRMED

    declared_payment_month: str | None = None

    @property
    def row_count(self) -> int:
        return len(self.rows)


USAGE_MONTH = re.compile(r"(\d{4})/(\d{2})/\d{2}")


def _usage_months(rows: list[DetailRow]) -> dict[str, int]:


    counts: dict[str, int] = {}
    for row in rows:
        match = USAGE_MONTH.fullmatch(row.usage_date_raw)
        if match:
            key = f"{int(match.group(1)):04d}-{int(match.group(2)):02d}"
            counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


def _decode(content: bytes) -> tuple[str, str]:
    for encoding in ENCODINGS:
        try:
            return content.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise UndecodableError(
        "許可されたエンコーディング（UTF-8 / CP932）のどれでも読めないバイト列がある"
    )


def _records(text: str) -> list[tuple[int, list[str]]]:


    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    records: list[tuple[int, list[str]]] = []
    seen = 0
    read_through = 0
    try:
        for record in reader:
            seen += 1
            if seen > MAX_RECORDS:
                raise TooManyRowsError(
                    f"レコードが {MAX_RECORDS} 件を超えている（空行を含む）"
                )


            height = sum(cell.count("\n") for cell in record)
            records.append((reader.line_num - height, record))
            read_through = reader.line_num
    except csv.Error as exc:
        raise UnparsableCsvError(f"CSV として解けない: {exc}", line=read_through + 1) from exc
    return records


def _is_card_info(record: list[str], *, padded: bool = False) -> bool:


    if len(record) < CARD_INFO_COLUMNS or MASKED_CARD_NUMBER.fullmatch(record[1].strip()) is None:
        return False
    if len(record) == CARD_INFO_COLUMNS:
        return True
    return (
        padded
        and not any(cell.strip() for cell in record[CARD_INFO_COLUMNS:])
        and bool(record[0].strip())
        and (
            len(record[0].strip()) > MAX_FIELD_CHARS
            or UNPADDED_USAGE_DATE.fullmatch(half_width_digits(record[0].strip())) is None
        )
        and _integer(record[2]) is None
    )


def _cells_fit(line: int, cells: list[str]) -> None:


    for cell in cells:
        if len(cell) > MAX_FIELD_CHARS:
            raise FieldTooLongError(
                f"{len(cell)} 文字は 1 項目の上限 {MAX_FIELD_CHARS} 文字を超えている",
                line=line,
            )


def _is_total_line(record: list[str]) -> bool:


    return (
        len(record) == len(COLUMNS)
        and not any(cell.strip() for cell in record[:5])
        and _integer(record[5]) is not None
    )


def _is_late_charge(record: list[str]) -> bool:


    return (
        len(record) == len(COLUMNS)
        and bool(record[0].strip())
        and bool(record[1].strip())
        and not record[2].strip()
        and not record[3].strip()
        and not record[4].strip()
        and _integer(record[5]) is not None
    )


def _is_meta(record: list[str], *, joined: bool) -> bool:


    return not joined and (_is_total_line(record) or _is_late_charge(record))


def _join_overflow(record: list[str]) -> list[str]:


    overflow = len(record) - len(COLUMNS)
    merchant_end = 2 + overflow
    return [record[0], ",".join(record[1:merchant_end]), *record[merchant_end:]]


def _integer(cell: str) -> int | None:


    text = cell.strip()
    if len(text) > MAX_FIELD_CHARS:
        return None
    text = half_width_digits(text)
    if len(text) > MAX_FIELD_CHARS or not INTEGER.fullmatch(text):
        return None
    return int(text)


def _is_consistent(reading: list[str], *, joined: bool) -> bool:


    if _is_meta(reading, joined=joined):
        return True
    amount, kind, count, billed = (_integer(cell) for cell in reading[2:6])
    return (
        amount is not None
        and amount == billed
        and kind == ALLOWED_PAYMENT_CODE
        and count == ALLOWED_PAYMENT_CODE
    )


def _trailing_blank_count(record: list[str]) -> int:
    count = 0
    for cell in reversed(record):
        if cell.strip():
            break
        count += 1
    return count


def _read_padded(line: int, record: list[str]) -> tuple[list[str], bool]:


    trailing = _trailing_blank_count(record)
    if trailing == 0:

        return _join_overflow(record), True
    width = len(COLUMNS)
    filled = len(record) - trailing
    if filled < width:


        return record[:width], False


    _cells_fit(line, record)
    readings = [
        (candidate, record[:width] if candidate == width else _join_overflow(record[:candidate]))
        for candidate in (filled, filled + 1)
    ]
    consistent = [
        (candidate, reading)
        for candidate, reading in readings
        if _is_consistent(reading, joined=candidate > width)
    ]
    if len(consistent) != 1:
        raise AmbiguousRowError(
            f"末尾の空の列を外す読み方のうち、金額の列が整合するものが {len(consistent)} 通りある",
            line=line,
        )
    chosen, reading = consistent[0]
    if chosen > filled and _integer(readings[0][1][2]) is not None:
        raise AmbiguousRowError(
            "広い側の読み方が店名へ取り込む列が、狭い側の読み方では円の整数の利用金額である",
            line=line,
        )
    return reading, chosen > width


def _padded_usage_date(raw: str) -> str:


    match = UNPADDED_USAGE_DATE.fullmatch(raw)
    if not match:
        return raw
    year, month, day = (int(part) for part in match.groups())
    return f"{year:04d}/{month:02d}/{day:02d}"


def _unconfirmed_check(
    kept: list[tuple[int, list[str]]],
    checks: list[tuple[str, str]],
    *,
    encoding: str,
    byte_count: int,
    excluded_lines: int,
) -> FormatCheck:


    width = len(UNCONFIRMED_COLUMNS)
    if len(kept) > MAX_ROWS:
        raise TooManyRowsError(f"明細 {len(kept)} 件は上限の {MAX_ROWS} 件を超えている")

    rows: list[DetailRow] = []
    declared: set[str] = set()
    for line, record in kept:
        if len(record) != width:
            raise ColumnCountError(
                f"列数が {len(record)} で、確定前の明細の {width} 列と違う",
                line=line,
            )
        for name, cell in zip(UNCONFIRMED_COLUMNS, record):
            if len(cell) > MAX_FIELD_CHARS:
                raise FieldTooLongError(
                    f"{len(cell)} 文字は 1 項目の上限 {MAX_FIELD_CHARS} 文字を超えている",
                    line=line,
                    column=name,
                )
        month = DECLARED_PAYMENT_MONTH.fullmatch(record[5].strip())
        if not month or not 1 <= int(month.group(2)) <= 12:
            raise PaymentMonthColumnError(
                "支払月の列が 'YY/MM の形ではない", line=line, column=UNCONFIRMED_COLUMNS[5]
            )
        declared.add(f"20{int(month.group(1)):02d}-{int(month.group(2)):02d}")
        rows.append(
            DetailRow(
                line=line,
                usage_date_raw=_padded_usage_date(record[0].strip()),
                merchant=record[1].strip(),
                amount_raw=record[6].strip(),
                payment_kind_raw=record[3].strip(),

                payment_count_raw="",
                billed_amount_raw=record[7].strip(),
                note="",
                reserved_raw=record[4].strip() + record[8].strip(),
                foreign_amount_raw=record[9].strip(),
                exchange_rate_raw=record[11].strip(),
            )
        )
    if len(declared) != 1:
        raise PaymentMonthColumnError(
            "支払月の列が行ごとに違う", column=UNCONFIRMED_COLUMNS[5]
        )
    declared_payment_month = next(iter(declared))


    checks.append(("レイアウト", f"確定前の明細（{width} 列）"))
    checks.append(("支払月", declared_payment_month))
    checks.append(("明細件数", f"{len(rows)} 件（上限 {MAX_ROWS}）"))

    months = _usage_months(rows)
    if len(months) > 1:
        raise MixedMonthsError(months)
    usage_month = next(iter(months), None)
    checks.append(("利用月", usage_month or "読める利用日が無い"))
    return FormatCheck(
        ok=True,
        rows=tuple(rows),
        card_info=None,
        encoding=encoding,
        byte_count=byte_count,
        excluded_lines=excluded_lines,
        checks=tuple(checks),
        usage_month=usage_month,
        layout=LAYOUT_UNCONFIRMED,
        declared_payment_month=declared_payment_month,
    )


def format_check(content: bytes) -> FormatCheck:


    checks: list[tuple[str, str]] = []

    byte_count = len(content)
    if byte_count > MAX_BYTES:
        raise TooLargeError(
            f"{byte_count} バイトは上限の {MAX_BYTES} バイトを超えている"
        )
    checks.append(("サイズ", f"{byte_count} バイト（上限 {MAX_BYTES}）"))

    if not content.strip():
        raise EmptyFileError("ファイルが空である")

    text, encoding = _decode(content)
    checks.append(("文字コード", encoding))

    records = _records(text)


    kept = [(line, record) for line, record in records if any(cell.strip() for cell in record)]
    excluded_lines = len(records) - len(kept)
    checks.append(("除外した空行", str(excluded_lines)))

    if not kept:
        raise EmptyFileError("読める行が 1 つも無い")

    card_line, card_record = kept[0]
    starts_with_card = _is_card_info(card_record, padded=True)
    if not starts_with_card and len(card_record) == len(UNCONFIRMED_COLUMNS):

        return _unconfirmed_check(
            kept, checks, encoding=encoding, byte_count=byte_count, excluded_lines=excluded_lines
        )
    if not starts_with_card:
        raise CardInfoLineError(
            "先頭の行が NL のカード情報行ではない"
            f"（{CARD_INFO_COLUMNS} 列で 2 列目が伏せ字のカード番号であること、"
            f"実際は {len(card_record)} 列）",
            line=card_line,
        )


    padded = len(card_record) > CARD_INFO_COLUMNS
    _cells_fit(card_line, card_record[:CARD_INFO_COLUMNS])
    card_info = CardInfo(
        holder=card_record[0].strip(),
        masked_number=card_record[1].strip(),
        card_name=card_record[2].strip() if len(card_record) > 2 else "",
    )


    sections = 1
    excluded_meta = 0
    detail_records: list[tuple[int, list[str]]] = []
    for line, record in kept[1:]:
        if _is_card_info(record, padded=padded):

            _cells_fit(line, record[:CARD_INFO_COLUMNS])
            sections += 1
            continue
        joined = False
        if len(record) > len(COLUMNS):

            if padded:
                record, joined = _read_padded(line, record)
            else:
                record, joined = _join_overflow(record), True
        if _is_meta(record, joined=joined):
            excluded_meta += 1
            continue
        detail_records.append((line, record))
    checks.append(("カード情報行", f"NL の 3 列として認識（{sections} 節）"))
    checks.append(("除外したメタデータ行", f"{excluded_meta} 件（合計行・遅延損害金）"))

    if not detail_records:

        raise NoDetailRowsError("カード情報行だけで、明細行が 1 つも無い")

    if len(detail_records) > MAX_ROWS:
        raise TooManyRowsError(
            f"明細 {len(detail_records)} 件は上限の {MAX_ROWS} 件を超えている"
        )

    rows: list[DetailRow] = []
    for line, record in detail_records:
        if len(record) != len(COLUMNS):


            raise ColumnCountError(
                f"列数が {len(record)} で、定義の {len(COLUMNS)} 列と違う",
                line=line,
            )
        for name, cell in zip(COLUMNS, record):
            if len(cell) > MAX_FIELD_CHARS:
                raise FieldTooLongError(
                    f"{len(cell)} 文字は 1 項目の上限 {MAX_FIELD_CHARS} 文字を超えている",
                    line=line,
                    column=name,
                )
        rows.append(
            DetailRow(
                line=line,

                usage_date_raw=_padded_usage_date(record[0].strip()),

                merchant=record[1].strip(),
                amount_raw=record[2].strip(),
                payment_kind_raw=record[3].strip(),
                payment_count_raw=record[4].strip(),
                billed_amount_raw=record[5].strip(),
                note=record[6].strip(),
            )
        )

    checks.append(("明細件数", f"{len(rows)} 件（上限 {MAX_ROWS}）"))

    months = _usage_months(rows)
    if len(months) > 1:
        raise MixedMonthsError(months)
    usage_month = next(iter(months), None)
    checks.append(("利用月", usage_month or "読める利用日が無い"))
    return FormatCheck(
        ok=True,
        rows=tuple(rows),
        card_info=card_info,
        encoding=encoding,
        byte_count=byte_count,
        excluded_lines=excluded_lines,
        checks=tuple(checks),
        usage_month=usage_month,
    )
