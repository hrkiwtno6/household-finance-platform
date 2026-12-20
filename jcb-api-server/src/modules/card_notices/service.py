

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from src.domain.refusals import Refusal
from src.infrastructure import clock
from src.infrastructure.finance_platform_client import FinancePlatformClient
from src.infrastructure.household_write_lock import REQUEST_WAIT_MS
from src.infrastructure.ingest_store import APP_NOTIFICATION_KIND, PostgresIngestStore, record_states
from src.infrastructure.postgres import postgres_connection
from src.modules.card_notices.repository import holds_card
from src.modules.card_notices.schemas import CardNotice
from src.modules.payment_flow.card_index import SourceCardIndex
from src.modules.payment_flow.paid_months import REFUSE_NEW_ROWS, PaidMonthRule
from src.modules.projection.service import ProjectionSyncService, project_messages
from src.modules.transactions.repository import PostgresTransactionRepository
from src.security.models import AccessContext


FUTURE_LEEWAY = timedelta(minutes=10)
OLDEST = timedelta(days=31)


NOTICES_PER_DAY = 500


MESSAGE_PREFIX = "notice-"


class NoticeRefused(Exception):

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Recorded:
    duplicate: bool
    rows: int = 0


def notice_message_id(notice: CardNotice) -> str:


    identity = json.dumps([notice.package, notice.notification_key, notice.posted_at], ensure_ascii=False)
    return MESSAGE_PREFIX + hashlib.sha256(identity.encode("utf-8")).hexdigest()


def record_notice(
    notice: CardNotice,
    *,
    access: AccessContext,
    card_index: SourceCardIndex,
    finance_platform: FinancePlatformClient | None = None,
    store: PostgresIngestStore | None = None,
) -> Recorded:
    finance_platform = finance_platform or FinancePlatformClient()
    store = store or PostgresIngestStore()
    owner_user_id = access.user_id
    group_id = access.group_id

    _check_posted_at(notice.posted_at)
    accepted = finance_platform.app_notification_sources().get(notice.package)
    if accepted is None:
        raise NoticeRefused("package_not_accepted")
    if not finance_platform.accepts_notice(
        accepted["accept_pattern"], title=notice.title, text=notice.text, big_text=notice.big_text,
    ):
        raise NoticeRefused("notice_not_accepted")
    source = accepted["source"]
    card = card_index.card_or_none(source)
    if card is None or not holds_card(owner_user_id, card.card_id):
        raise NoticeRefused("card_not_held")

    body = finance_platform.notice_body(
        package=notice.package,
        notification_key=notice.notification_key,
        posted_at_ms=notice.posted_at,
        title=notice.title,
        text=notice.text,
        big_text=notice.big_text,
    )
    checksum = hashlib.sha256(body).hexdigest()
    message_id = notice_message_id(notice)

    state = store.notice_state(owner_user_id, message_id)
    if state is None:
        if store.recent_message_count(owner_user_id, prefix=MESSAGE_PREFIX) >= NOTICES_PER_DAY:
            raise NoticeRefused("too_many_notices")
        store.store_messages([{
            "message_id": message_id,
            "body": body,
            "source": source,
            "owner_user_id": owner_user_id,
            "group_id": group_id,
            "received_at": datetime.fromtimestamp(notice.posted_at / 1000, tz=timezone.utc),
            "kind": APP_NOTIFICATION_KIND,
        }])
        state = store.notice_state(owner_user_id, message_id)
    if state is None or state["content_sha256"] != checksum or state["source"] != source:


        raise Refusal("notice_conflict")
    if state["status"] == "processed":
        return Recorded(duplicate=True)
    if state["status"] != "ingested":
        _parse(
            store, finance_platform,
            message_id=message_id, source=source, document_id=state["document_id"], body=body,
            owner_user_id=owner_user_id, group_id=group_id,
        )
    return Recorded(duplicate=False, rows=_project(
        finance_platform, card_index, message_id=message_id, owner_user_id=owner_user_id, group_id=group_id,
    ))


def _check_posted_at(posted_at_ms: int) -> None:


    now_ms = int(clock.now().timestamp() * 1000)
    ahead_ms = int(FUTURE_LEEWAY.total_seconds() * 1000)
    behind_ms = int(OLDEST.total_seconds() * 1000)
    if not now_ms - behind_ms <= posted_at_ms <= now_ms + ahead_ms:
        raise NoticeRefused("posted_at_out_of_range")


def _parse(store, finance_platform, *, message_id, source, document_id, body, owner_user_id, group_id) -> None:
    writer = store.canonical_writer(
        owner_user_id=owner_user_id, group_id=group_id, document_ids={message_id: document_id},
    )
    outcomes = finance_platform.ingest_queued_bodies(
        [{"message_id": message_id, "source": source, "owner_user_id": owner_user_id, "body": body}],
        writer,
        group_id=group_id,
    )
    outcome = next((outcome for outcome in outcomes if outcome.get("key") == message_id), None)
    error = None if outcome is None else outcome.get("error")
    if outcome is None or error is not None:

        store.update_states([{
            "message_id": message_id,
            "owner_user_id": owner_user_id,
            "status": "error",
            "error_message": type(error).__name__ if error is not None else "no outcome",
        }])
        if error is None or isinstance(error, ValueError):


            raise NoticeRefused("notice_unparsable")
        raise error
    store.update_states([{"message_id": message_id, "owner_user_id": owner_user_id, "status": "ingested"}])


def _project(finance_platform, card_index, *, message_id, owner_user_id, group_id) -> int:


    paid_months = PaidMonthRule(card_index, REFUSE_NEW_ROWS)
    projected = project_messages(finance_platform, [message_id], owner_user_id=owner_user_id, owner_group_id=group_id)
    with postgres_connection() as conn:
        try:
            rows = ProjectionSyncService(
                PostgresTransactionRepository(conn, write_wait_ms=REQUEST_WAIT_MS),
                finance_platform,
                paid_months=paid_months,
                owner_user_id=owner_user_id,
                owner_group_id=group_id,
            ).sync_projected(projected)
        except Refusal as refusal:


            record_states(conn, [{
                "message_id": message_id,
                "owner_user_id": owner_user_id,
                "status": "error",
                "error_message": refusal.code,
            }])
            raise
        record_states(conn, [{"message_id": message_id, "owner_user_id": owner_user_id, "status": "processed"}])
        return rows
