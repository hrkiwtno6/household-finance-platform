

from __future__ import annotations

import unicodedata
from collections import Counter
from datetime import date

import psycopg2

from src.domain import idempotency
from src.infrastructure.household_write_lock import (
    REQUEST_WAIT_MS,
    LedgerBusyError,
    acquire_household_write_lock,
    is_busy,
)
from src.infrastructure.postgres import postgres_connection
from src.modules.nl_reconciliation import application, ledger_writer, plan_store, population, service
from src.modules.nl_reconciliation.failure import ApplicationFailedError
from src.modules.nl_statement.tab_reader import DATE_COLUMN, AddedRow, RowsInvalidError, read_added_rows
from src.modules.payment_flow.card_index import SourceCardIndex
from src.security.models import AccessContext

__all__ = [
    "AccessWithdrawnError",
    "AdditionFailedError",
    "AdditionRefusedError",
    "CardUndeterminedError",
    "DuplicateRowsError",
    "HiddenRowsError",
    "PeriodClosedError",
    "add_statement_rows",
]


ID_PREFIX = "nladd"


class AdditionRefusedError(RuntimeError):


    code: str

    def __init__(self) -> None:
        super().__init__(f"the rows were refused: {self.code}")


class DuplicateRowsError(AdditionRefusedError):

    code = "additions_duplicate"

    def __init__(self, lines: list[dict]) -> None:
        super().__init__()
        self.lines = lines


class HiddenRowsError(AdditionRefusedError):

    code = "additions_hidden_rows"


class CardUndeterminedError(AdditionRefusedError):

    code = "additions_card_undetermined"


class PeriodClosedError(AdditionRefusedError):

    code = "period_closed"


class AccessWithdrawnError(RuntimeError):
    pass


class AdditionFailedError(RuntimeError):

    def __init__(self, stage: str, *, sqlstate: str | None = None, constraint: str | None = None) -> None:
        super().__init__(f"the addition failed at {stage}")
        self.stage = stage
        self.sqlstate = sqlstate
        self.constraint = constraint


def _database_failure(stage: str, exc: psycopg2.Error) -> Exception:
    if is_busy(exc):
        return LedgerBusyError()
    return AdditionFailedError(
        stage,
        sqlstate=getattr(exc, "pgcode", None),
        constraint=getattr(getattr(exc, "diag", None), "constraint_name", None),
    )


def _row_ids(access: AccessContext, key: str, count: int) -> list[str]:
    return [
        idempotency.derived_id(ID_PREFIX, access.group_id, access.user_id, key, str(ordinal))
        for ordinal in range(1, count + 1)
    ]


def _answer_a_resend(connection, *, access: AccessContext, key: str, rows: list[AddedRow]) -> int | None:


    ids = _row_ids(access, key, len(rows) + 1)
    named = population.read_rows_named(connection, access=access, transaction_ids=ids)
    if ids[0] not in named:
        return None
    if ids[-1] in named:
        idempotency.refuse_reuse()
    for row, transaction_id in zip(rows, ids):
        found = named.get(transaction_id)
        if (
            found is None
            or found.deleted
            or not found.mine
            or found.usage_day != row.day
            or found.signed_amount != row.amount
            or found.merchant != row.merchant
        ):
            idempotency.refuse_reuse()
    return len(rows)


def _payment_months(cursor, rows: list[AddedRow], config: dict) -> set[date]:
    by_day: dict[date, date | None] = {}
    in_range: dict[date, bool] = {}
    months: set[date] = set()
    for row in rows:
        if row.day not in by_day:
            by_day[row.day] = service._payment_month_of(row.day, config)
        payment_month = by_day[row.day]
        if payment_month is not None and payment_month not in in_range:
            in_range[payment_month] = plan_store.month_is_in_range(
                cursor, payment_month, months_back=service.MAX_MONTHS_BACK
            )
        if payment_month is None or not in_range[payment_month]:
            raise RowsInvalidError("利用日の支払月が範囲の外", line=row.line, column=DATE_COLUMN)
        months.add(payment_month)
    return months


def _text_key(text: str) -> str:
    return unicodedata.normalize("NFKC", text).strip()


def _file_key(row: AddedRow) -> tuple:


    return (row.day, row.amount, _text_key(row.merchant), *(_text_key(cell) for cell in row.cells[3:]))


def _duplicate_lines(rows: list[AddedRow], existing: frozenset[int]) -> list[dict]:
    copies = Counter(_file_key(row) for row in rows)
    lines = []
    for row in sorted(rows, key=lambda row: row.line):
        if row.line in existing:
            lines.append({"line": row.line, "against": "existing"})
        elif copies[_file_key(row)] > 1:
            lines.append({"line": row.line, "against": "file"})
    return lines


def add_statement_rows(content: bytes, *, key: str, access: AccessContext, card_index: SourceCardIndex) -> int:
    rows = read_added_rows(content)
    stage = "lock"
    with postgres_connection() as connection:
        try:
            cursor = connection.cursor()
            acquire_household_write_lock(cursor, [access.group_id], wait_ms=REQUEST_WAIT_MS)
            stage = "access"
            now = application.hold_access(connection, access)
            if now is None:
                raise AccessWithdrawnError("the caller can no longer write to this household")
            stage = "resend"
            answered = _answer_a_resend(connection, access=now, key=key, rows=rows)
            if answered is not None:
                connection.rollback()
                return answered

            stage = "card"
            card = population.sole_statement_card(connection, access=now)
            if population.card_for_new_rows(connection, access=now) != card.card_id:
                raise CardUndeterminedError()
            config = service._card_config(card_index)

            stage = "range"
            payment_months = _payment_months(cursor, rows, config)

            stage = "conflicts"
            conflicts = population.read_addition_conflicts(
                connection,
                access=now,
                labels=config["source_labels"],
                rows=[(row.line, row.day, row.amount, row.merchant) for row in rows],
            )
            if conflicts.hidden:
                raise HiddenRowsError()
            duplicates = _duplicate_lines(rows, conflicts.existing_lines)
            if duplicates:
                raise DuplicateRowsError(duplicates)

            stage = "period"
            if payment_months & service.paid_payment_months(connection, access=now):
                raise PeriodClosedError()

            stage = "insert"
            ids = _row_ids(now, key, len(rows))
            insert_failure: AdditionFailedError | None = None
            try:
                added = ledger_writer.insert_added_rows(
                    cursor,
                    access=now,
                    rows=[(transaction_id, row.day, row.amount, row.merchant) for transaction_id, row in zip(ids, rows)],
                )
            except ApplicationFailedError as exc:


                insert_failure = AdditionFailedError(exc.stage, sqlstate=exc.sqlstate, constraint=exc.constraint)
            if insert_failure is not None:
                raise insert_failure from None

            stage = "stand"
            if not population.added_rows_stand(
                connection, access=now, detail_ids=list(added.values()), card_id=card.card_id
            ):


                raise AdditionFailedError("origin_stamp")
            stage = "commit"
            connection.commit()
            return len(added)
        except psycopg2.Error as exc:

            failure = _database_failure(stage, exc)
        raise failure from None
