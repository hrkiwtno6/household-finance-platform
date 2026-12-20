from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable, Collection, Iterable, Optional

from src.domain.calendar_months import month_text
from src.domain.refusals import Refusal
from src.modules.payment_flow.card_index import (
    SourceCard,
    SourceCardIndex,
    add_months,
    billing_boundary,
    held_cards,
)
from src.modules.payment_flow.repository import PaymentFlowRepository
from src.security.models import AccessContext


@dataclass(frozen=True)
class PaymentContext:
    card_id: str
    payment_id: str
    source: str
    account_name: str


@dataclass(frozen=True)
class CardChange:


    current: SourceCard
    target: SourceCard
    source: Optional[str]


def payment_context(card: SourceCard, usage_date: date | datetime) -> PaymentContext:
    day = usage_date.date() if isinstance(usage_date, datetime) else usage_date
    billing_period = card.billing_period
    start_offset = int(billing_period["start_month_offset"])
    end_offset = int(billing_period["end_month_offset"])
    usage_month = day.replace(day=1)
    for offset in range(start_offset, end_offset + 1):
        try:
            payment_month = add_months(usage_month, -offset)
            start = billing_boundary(payment_month, start_offset, billing_period["start_day"])
            end = billing_boundary(payment_month, end_offset, billing_period["end_day"])
        except ValueError:


            continue
        if start <= day <= end:
            return PaymentContext(
                card_id=card.card_id,
                payment_id=f"{card.card_id}:{month_text(payment_month)}",
                source=card.label,
                account_name=card.display_name,
            )
    raise Refusal("outside_billing_period")


def context_of_entry(index: SourceCardIndex, card_id: Optional[str], usage_date: date | datetime) -> Optional[PaymentContext]:


    card = index.find(card_id)
    if card is None:
        return None
    try:
        return payment_context(card, usage_date)
    except Refusal as refusal:
        if refusal.code != "outside_billing_period":
            raise
        return None


def decide_card_change(
    index: SourceCardIndex,
    stored_source: Optional[str],
    card_id: Optional[str],
    *,
    manual: bool,
    holds: Callable[[], Collection[str]],
) -> CardChange:


    target = None
    if card_id is not None:
        target = index.find(card_id)
        if target is None:
            raise Refusal("card_invalid")
    current = index.card_or_none(stored_source)
    if current is None:
        raise Refusal("card_unresolved")
    if target is None or target.card_id == current.card_id:
        return CardChange(current=current, target=current, source=None)
    if not manual:
        raise Refusal("card_mismatch")
    if target.card_id not in holds():
        raise Refusal("card_invalid")
    return CardChange(current=current, target=target, source=target.label)


def card_options(index: SourceCardIndex, held_card_ids: Collection[str]) -> list[dict]:


    cards = held_cards(index, held_card_ids)
    default = next((card for card in cards if card.manual_entry_default), cards[0] if cards else None)
    return [
        {
            "card_id": card.card_id,
            "label": card.label,
            "display_name": card.display_name,
            "is_default": card is default,
        }
        for card in cards
    ]


def is_manual_transaction_id(transaction_id: Optional[str]) -> bool:
    return isinstance(transaction_id, str) and transaction_id.startswith("manual-")


class PaymentFlowService:
    def __init__(self, *, card_index: SourceCardIndex, conn=None):


        self._repository = PaymentFlowRepository(conn)
        self._card_index = card_index
        self._held: dict[str, frozenset[str]] = {}

    @property
    def card_index(self) -> SourceCardIndex:
        return self._card_index

    def get_statuses(self, group_id: str) -> list[dict]:
        return self._repository.load_statuses(group_id)

    def put_status(self, payment_id: str, status: str, access: AccessContext) -> dict:


        return self._repository.save_status(access.group_id, payment_id, status, access.user_id)

    def held_card_ids(self, group_id: str) -> frozenset[str]:
        if group_id not in self._held:
            self._held[group_id] = frozenset(self._repository.load_held_card_ids(group_id))
        return self._held[group_id]

    def ensure_payments_open(
        self, payment_ids: Iterable[str], *, group_id: str, statuses: list[dict] | None = None
    ) -> None:


        if statuses is None:
            statuses = self._repository.load_statuses(group_id)
        paid = {item.get("payment_id") for item in statuses if item.get("status") == "paid"}
        if any(payment_id in paid for payment_id in payment_ids):
            raise Refusal("period_closed")

    def ensure_payment_period_open(
        self, payment_id: str, *, group_id: str, statuses: list[dict] | None = None
    ) -> None:
        self.ensure_payments_open([payment_id], group_id=group_id, statuses=statuses)

    def ensure_change_allowed(
        self,
        stored_source: Optional[str],
        current_usage_date: datetime,
        card_id: Optional[str] = None,
        usage_date: Optional[datetime] = None,
        *,
        manual: bool,
        group_id: str,
        statuses: list[dict] | None = None,
    ) -> CardChange:


        change = decide_card_change(
            self.card_index,
            stored_source,
            card_id,
            manual=manual,
            holds=lambda: self.held_card_ids(group_id),
        )
        leaving = payment_context(change.current, current_usage_date)
        entering = payment_context(change.target, usage_date if usage_date is not None else current_usage_date)
        self.ensure_payments_open(
            [leaving.payment_id, entering.payment_id], group_id=group_id, statuses=statuses
        )
        return change

    def ensure_row_open(
        self,
        stored_source: Optional[str],
        usage_date: datetime,
        *,
        group_id: str,
        statuses: list[dict] | None = None,
    ) -> PaymentContext:
        card = self.card_index.card_or_none(stored_source)
        if card is None:
            raise Refusal("card_unresolved")
        context = payment_context(card, usage_date)
        self.ensure_payments_open([context.payment_id], group_id=group_id, statuses=statuses)
        return context

    def open_new_entry(self, card_id: Optional[str], usage_date: datetime, *, group_id: str) -> PaymentContext:


        card = self.card_index.find(card_id)
        if card is None or card.card_id not in self.held_card_ids(group_id):
            raise Refusal("card_invalid")
        context = payment_context(card, usage_date)
        self.ensure_payments_open([context.payment_id], group_id=group_id)
        return context
