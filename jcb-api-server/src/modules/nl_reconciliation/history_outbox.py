

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from src.modules.nl_reconciliation.failure import ApplicationFailedError


TABLE = "nl_reconciliation_history_outbox"
PAYLOAD_SCHEMA = 1


PAYLOAD_INVALID = "payload_invalid"
BIGQUERY_REJECTED = "bigquery_rejected"
BIGQUERY_UNAVAILABLE = "bigquery_unavailable"
DUPLICATE_ROWS = "duplicate_rows"
UNEXPECTED = "unexpected"
FAILURE_KINDS = (PAYLOAD_INVALID, BIGQUERY_REJECTED, BIGQUERY_UNAVAILABLE, DUPLICATE_ROWS, UNEXPECTED)


COUNT_KEYS = (
    "created", "updated", "unchanged", "deleted",
    "updates_declined", "deletes_kept", "deletes_withheld", "merchants_kept", "lines_skipped",
)
EVENT_KEYS = ("kind", "detail_id", "line_id", "transaction_id", "changed")
PAYLOAD_KEYS = (
    "schema", "plan_id", "group_id", "asker_user_id", "statement_id", "statement_version_no",
    "payment_month", "applied_at", "counts", "events",
)


@dataclass(frozen=True)
class Pending:
    plan_id: str
    payload: dict
    attempts: int


def utc_text(moment: datetime) -> str:


    if moment.tzinfo is not None:
        raise ValueError("applied_at must be the database's naive UTC timestamp")

    return moment.isoformat(timespec="microseconds") + "Z"


def payload_of(
    *, application, group_id: str, asker_user_id: str, statement_id: int, events
) -> dict:

    counts = {**application.counts, **application.exceptions}
    return {
        "schema": PAYLOAD_SCHEMA,
        "plan_id": application.plan_id,
        "group_id": group_id,
        "asker_user_id": asker_user_id,
        "statement_id": int(statement_id),
        "statement_version_no": int(application.statement_version),
        "payment_month": application.payment_month.isoformat(),
        "applied_at": utc_text(application.applied_at),
        "counts": {name: int(counts[name]) for name in COUNT_KEYS},
        "events": [
            {
                "kind": kind,
                "detail_id": int(detail_id),
                "line_id": None if line_id is None else int(line_id),
                "transaction_id": transaction_id,
                "changed": list(changed),
            }
            for kind, detail_id, line_id, transaction_id, changed in events
        ],
    }


def enqueue(cursor, *, plan_id: str, group_id: str, payload: dict) -> None:


    cursor.execute(
        "INSERT INTO nl_reconciliation_history_outbox (plan_id, group_id, payload) VALUES (%s, %s, %s::jsonb)",
        (plan_id, group_id, json.dumps(payload, ensure_ascii=False, sort_keys=True)),
    )
    if cursor.rowcount != 1:
        raise ApplicationFailedError("history_outbox")


def claim_one(cursor, *, skip=()) -> Pending | None:


    cursor.execute(
        "SELECT plan_id, payload, attempts FROM nl_reconciliation_history_outbox "
        "WHERE exported_at IS NULL AND NOT (plan_id = ANY(%s)) "
        "ORDER BY attempts, enqueued_at, plan_id LIMIT 1 FOR UPDATE SKIP LOCKED",
        (list(skip),),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    payload = row[1] if isinstance(row[1], dict) else json.loads(row[1])
    return Pending(plan_id=row[0], payload=payload, attempts=int(row[2]))


def mark_exported(cursor, *, plan_id: str) -> bool:
    cursor.execute(
        "UPDATE nl_reconciliation_history_outbox SET exported_at = timezone('UTC', now()) "
        "WHERE plan_id = %s AND exported_at IS NULL",
        (plan_id,),
    )
    return cursor.rowcount == 1


def mark_failed(cursor, *, plan_id: str, kind: str) -> bool:
    if kind not in FAILURE_KINDS:
        kind = UNEXPECTED
    cursor.execute(
        "UPDATE nl_reconciliation_history_outbox SET attempts = attempts + 1, last_failure = %s "
        "WHERE plan_id = %s AND exported_at IS NULL",
        (kind, plan_id),
    )
    return cursor.rowcount == 1


def unsent_count(cursor) -> int:
    cursor.execute("SELECT count(*) FROM nl_reconciliation_history_outbox WHERE exported_at IS NULL")
    row = cursor.fetchone()
    return int(row[0]) if row else 0
