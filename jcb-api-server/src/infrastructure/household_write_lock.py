

from __future__ import annotations

import os

import psycopg2

LOCK_NAMESPACE = "transaction-details-write:"


REQUEST_WAIT_MS = 3000

BATCH_WAIT_MS = 10000


IDLE_IN_TRANSACTION_MS = 30000
WAIT_ENV = "HOUSEHOLD_WRITE_LOCK_WAIT_MS"

_BUSY_SQLSTATES = ("55P03", "40P01")


STATEMENT_LOCK_SQL = (
    "set_config('lock_timeout', %s, true) AS household_write_wait(setting) "
    "CROSS JOIN LATERAL pg_advisory_xact_lock("
    "hashtextextended(%s, 0 * char_length(household_write_wait.setting))) AS household_write_lock"
)


class LedgerBusyError(RuntimeError):


    def __init__(self) -> None:
        super().__init__("the household's ledger is busy with another write; try again")


def is_busy(exc: BaseException) -> bool:
    return isinstance(exc, psycopg2.Error) and getattr(exc, "pgcode", None) in _BUSY_SQLSTATES


def _positive(value, what: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{what} must be a positive integer of milliseconds") from exc
    if isinstance(value, bool) or number <= 0:

        raise ValueError(f"{what} must be a positive integer of milliseconds")
    return number


def _override() -> int | None:


    raw = os.getenv(WAIT_ENV)
    if raw is None or not raw.strip():
        return None
    value = _positive(raw.strip(), WAIT_ENV)
    if value > BATCH_WAIT_MS:
        raise ValueError(f"{WAIT_ENV} must not exceed {BATCH_WAIT_MS} milliseconds")
    return value


def validate_configuration() -> None:


    _override()


def _wait_ms(wait_ms: int) -> int:

    wait = _positive(wait_ms, "wait_ms")
    override = _override()
    return wait if override is None else override


def statement_lock_parameters(group_id, *, wait_ms: int) -> tuple[str, str]:


    if group_id is None or not str(group_id).strip():
        raise ValueError("the household write lock needs the household it is taken for")
    return f"{_wait_ms(wait_ms)}ms", LOCK_NAMESPACE + str(group_id)


def acquire_household_write_lock(cursor, group_ids, *, wait_ms: int) -> None:


    if isinstance(group_ids, str) or group_ids is None:
        raise ValueError("pass the households as a list; a bare string or None names no household")
    households = list(group_ids)


    if not households or any(group_id is None or not str(group_id).strip() for group_id in households):
        raise ValueError("the household write lock needs every household it is taken for")
    keys = sorted({str(group_id) for group_id in households})
    connection = getattr(cursor, "connection", None)
    if connection is not None and connection.autocommit:

        raise ValueError("the household write lock needs a transaction; this connection is in autocommit")
    wait = _wait_ms(wait_ms)
    failure = None
    try:

        cursor.execute(
            "SELECT set_config('lock_timeout', %s, true), "
            "set_config('idle_in_transaction_session_timeout', %s, true); "
            "SELECT pg_advisory_xact_lock(hashtextextended(key, 0)) "
            "FROM unnest(%s::text[]) WITH ORDINALITY AS wanted(key, position) ORDER BY position",
            (f"{wait}ms", f"{IDLE_IN_TRANSACTION_MS}ms", [LOCK_NAMESPACE + key for key in keys]),
        )
    except psycopg2.Error as exc:
        if not is_busy(exc):
            raise
        failure = LedgerBusyError()
    if failure is not None:


        raise failure from None
