

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime

from src.modules.nl_reconciliation.failure import ApplicationFailedError

COUNT_NAMES = ("created", "updated", "unchanged", "deleted")
EXCEPTION_NAMES = ("updates_declined", "deletes_kept", "deletes_withheld", "merchants_kept", "lines_skipped")

EVENT_CREATED = "created"
EVENT_UPDATED = "updated"
EVENT_ADOPTED = "adopted"
EVENT_DELETED = "deleted"
EVENT_UPDATE_DECLINED = "update_declined"
EVENT_DELETE_KEPT = "delete_kept"
EVENT_DELETE_WITHHELD = "delete_withheld"

_COLUMNS = (
    "plan_id, idempotency_key_sha256, payment_month, statement_version_no, applied_at, "
    "created_count, updated_count, unchanged_count, deleted_count, "
    "updates_declined, deletes_kept, deletes_withheld, merchants_kept, lines_skipped"
)


_STAGE = "record_rows"


@dataclass(frozen=True)
class Application:
    plan_id: str
    key_sha256: str
    payment_month: date
    statement_version: int
    applied_at: datetime
    counts: dict
    exceptions: dict


def key_digest(plan_id: str, idempotency_key: str) -> str:
    return hashlib.sha256(f"{plan_id}|{idempotency_key}".encode("utf-8")).hexdigest()


def _from(row) -> Application:
    return Application(
        plan_id=row[0],
        key_sha256=row[1],
        payment_month=row[2],
        statement_version=int(row[3]),
        applied_at=row[4],
        counts=dict(zip(COUNT_NAMES, (int(value) for value in row[5:9]))),
        exceptions=dict(zip(EXCEPTION_NAMES, (int(value) for value in row[9:14]))),
    )


def read(cursor, *, plan_id: str, asker_user_id: str, group_id: str) -> Application | None:
    cursor.execute(
        f"SELECT {_COLUMNS} FROM nl_reconciliation_applications "
        "WHERE plan_id = %s AND asker_user_id = %s AND group_id = %s",
        (plan_id, asker_user_id, group_id),
    )
    row = cursor.fetchone()
    return _from(row) if row else None


def insert(
    cursor,
    *,
    plan_id: str,
    asker_user_id: str,
    group_id: str,
    key_sha256: str,
    statement_id: int,
    statement_version: int,
    payment_month: date,
    counts: dict,
    exceptions: dict,
) -> Application:
    cursor.execute(
        f"""
        INSERT INTO nl_reconciliation_applications (
            plan_id, asker_user_id, group_id, idempotency_key_sha256, statement_id, statement_version_no,
            payment_month, created_count, updated_count, unchanged_count, deleted_count,
            updates_declined, deletes_kept, deletes_withheld, merchants_kept, lines_skipped
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING {_COLUMNS}
        """,
        (
            plan_id, asker_user_id, group_id, key_sha256, statement_id, statement_version, payment_month,
            *(int(counts[name]) for name in COUNT_NAMES),
            *(int(exceptions[name]) for name in EXCEPTION_NAMES),
        ),
    )
    row = cursor.fetchone()
    if row is None:
        raise ApplicationFailedError(_STAGE)
    return _from(row)


def insert_events(cursor, *, plan_id: str, group_id: str, statement_id: int, events) -> None:


    events = list(events)
    if not events:
        return
    cursor.execute(
        "INSERT INTO nl_reconciliation_events (plan_id, group_id, statement_id, kind, detail_id, line_id, changed) "
        "SELECT %(plan_id)s, %(group_id)s, %(statement_id)s, v.kind, v.detail_id, v.line_id, "
        "       COALESCE(string_to_array(NULLIF(v.changed, ''), ','), '{}'::text[]) "
        "FROM unnest(%(kinds)s::text[], %(detail_ids)s::bigint[], %(line_ids)s::bigint[], %(changed)s::text[]) "
        "AS v (kind, detail_id, line_id, changed) "
        "RETURNING id",
        {
            "plan_id": plan_id,
            "group_id": group_id,
            "statement_id": statement_id,
            "kinds": [kind for kind, _, _, _ in events],
            "detail_ids": [detail_id for _, detail_id, _, _ in events],
            "line_ids": [line_id for _, _, line_id, _ in events],

            "changed": [",".join(changed) for _, _, _, changed in events],
        },
    )
    if len(cursor.fetchall()) != len(events):
        raise ApplicationFailedError(_STAGE)
