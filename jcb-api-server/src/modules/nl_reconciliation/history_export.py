

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime

from src.infrastructure.postgres import postgres_connection
from src.modules.nl_reconciliation import history_outbox

_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_MONTH = re.compile(r"[0-9]{4}-[0-9]{2}-01")
_MOMENT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z")
_EVENT_KINDS = (
    "created", "updated", "adopted", "deleted", "update_declined", "delete_kept", "delete_withheld",
)
_CHANGED = ("merchant", "scope")


COUNT_COLUMNS = {
    "created": "created_count",
    "updated": "updated_count",
    "unchanged": "unchanged_count",
    "deleted": "deleted_count",
    "updates_declined": "updates_declined",
    "deletes_kept": "deletes_kept",
    "deletes_withheld": "deletes_withheld",
    "merchants_kept": "merchants_kept",
    "lines_skipped": "lines_skipped",
}


class PayloadInvalid(ValueError):
    pass


@dataclass(frozen=True)
class ExportResult:
    exported: int
    failed: int = 0
    remaining: int = 0

    kinds: tuple = ()


def _integer(value, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise PayloadInvalid("an integer is out of shape")
    return value


def _identifier(value) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise PayloadInvalid("an identifier is out of shape")
    return value


def history_row(payload: dict) -> dict:
    if not isinstance(payload, dict) or tuple(sorted(payload)) != tuple(sorted(history_outbox.PAYLOAD_KEYS)):
        raise PayloadInvalid("the payload keys are out of shape")

    if isinstance(payload["schema"], bool) or payload["schema"] != history_outbox.PAYLOAD_SCHEMA:
        raise PayloadInvalid("the payload schema is unknown")
    if not isinstance(payload["plan_id"], str) or not re.fullmatch(r"nlrp_[A-Za-z0-9_-]{8,64}", payload["plan_id"]):
        raise PayloadInvalid("the plan id is out of shape")
    counts = payload["counts"]
    if not isinstance(counts, dict) or tuple(sorted(counts)) != tuple(sorted(COUNT_COLUMNS)):
        raise PayloadInvalid("the counts are out of shape")
    if not isinstance(payload["payment_month"], str) or not _MONTH.fullmatch(payload["payment_month"]):
        raise PayloadInvalid("the payment month is out of shape")
    if not isinstance(payload["applied_at"], str) or not _MOMENT.fullmatch(payload["applied_at"]):
        raise PayloadInvalid("the applied time is out of shape")
    events = payload["events"]
    if not isinstance(events, list):
        raise PayloadInvalid("the events are out of shape")
    for event in events:
        if not isinstance(event, dict) or tuple(sorted(event)) != tuple(sorted(history_outbox.EVENT_KEYS)):
            raise PayloadInvalid("an event is out of shape")
        if event["kind"] not in _EVENT_KINDS:
            raise PayloadInvalid("an event kind is unknown")
        _integer(event["detail_id"], minimum=1)
        if event["line_id"] is not None:
            _integer(event["line_id"], minimum=1)
        if event["transaction_id"] is not None:
            _identifier(event["transaction_id"])
        if not isinstance(event["changed"], list) or any(name not in _CHANGED for name in event["changed"]):
            raise PayloadInvalid("the changed fields are out of shape")


    try:
        applied_at = datetime.strptime(payload["applied_at"], "%Y-%m-%dT%H:%M:%S.%fZ")
        payment_month = date.fromisoformat(payload["payment_month"])
    except ValueError:
        raise PayloadInvalid("a date does not exist") from None
    row = {
        "applied_date": applied_at.date().isoformat(),
        "plan_id": payload["plan_id"],
        "group_id": _identifier(payload["group_id"]),
        "asker_user_id": _identifier(payload["asker_user_id"]),
        "statement_id": _integer(payload["statement_id"], minimum=1),
        "statement_version_no": _integer(payload["statement_version_no"], minimum=1),
        "payment_month": payment_month.isoformat(),
        "applied_at": payload["applied_at"],
        "events_json": json.dumps(events, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        "payload_schema": history_outbox.PAYLOAD_SCHEMA,
    }
    for name, column in COUNT_COLUMNS.items():
        row[column] = _integer(counts[name])
    return row


def _failure_kind(exc: BaseException) -> str:
    kind = getattr(exc, "history_failure_kind", None)
    return kind if kind in history_outbox.FAILURE_KINDS else history_outbox.UNEXPECTED


def export_pending(*, connect=postgres_connection, store=None, store_factory=None, limit: int = 50) -> ExportResult:


    if limit < 1:
        raise ValueError("limit must be at least 1")
    if store is None and store_factory is None:
        raise ValueError("a store or a store factory is required")
    exported = 0
    failed: list = []
    seen: list = []
    with connect() as connection:
        for _ in range(limit):
            cursor = connection.cursor()
            pending = history_outbox.claim_one(cursor, skip=seen)
            if pending is None:
                connection.rollback()
                break
            seen.append(pending.plan_id)
            try:
                row = history_row(pending.payload)
            except PayloadInvalid:
                history_outbox.mark_failed(cursor, plan_id=pending.plan_id, kind=history_outbox.PAYLOAD_INVALID)
                connection.commit()
                failed.append(history_outbox.PAYLOAD_INVALID)
                continue
            if store is None:
                try:
                    store = store_factory()
                except BaseException:

                    connection.rollback()
                    raise
            try:
                store.put(row, attempt=pending.attempts)
            except Exception as exc:
                kind = _failure_kind(exc)
                history_outbox.mark_failed(cursor, plan_id=pending.plan_id, kind=kind)
                connection.commit()
                failed.append(kind)
                continue
            history_outbox.mark_exported(cursor, plan_id=pending.plan_id)
            connection.commit()
            exported += 1
        remaining = history_outbox.unsent_count(connection.cursor())
        connection.rollback()
    return ExportResult(exported=exported, failed=len(failed), remaining=remaining, kinds=tuple(failed))
