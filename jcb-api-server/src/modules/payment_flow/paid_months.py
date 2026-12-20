

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime
from typing import Iterable, NoReturn, Optional

from src.domain.refusals import Refusal
from src.modules.payment_flow.card_index import SourceCardIndex, build_source_card_index, finance_platform_root
from src.modules.payment_flow.service import payment_context

logger = logging.getLogger(__name__)

SKIP_NEW_ROWS = "skip"
REFUSE_NEW_ROWS = "refuse"
_NEW_ROW_POLICIES = frozenset({SKIP_NEW_ROWS, REFUSE_NEW_ROWS})


@dataclass(frozen=True)
class PaidMonthRule:

    card_index: SourceCardIndex
    new_rows: str

    def __post_init__(self) -> None:
        if not isinstance(self.card_index, SourceCardIndex):
            raise TypeError("a paid-month rule needs the card index the months are told with")
        if self.new_rows not in _NEW_ROW_POLICIES:
            raise ValueError(f"new_rows must be one of {sorted(_NEW_ROW_POLICIES)}")


def batch_paid_month_rule() -> PaidMonthRule:


    return PaidMonthRule(card_index=build_source_card_index(finance_platform_root()), new_rows=SKIP_NEW_ROWS)


def paid_payment_ids(cursor, group_ids: Iterable[str]) -> set[tuple[str, str]]:
    groups = sorted({group_id for group_id in group_ids if group_id})
    if not groups:
        return set()
    cursor.execute(
        """
        SELECT group_id, payment_id
        FROM payment_statuses
        WHERE group_id = ANY(%s)
          AND status = 'paid'
        """,
        (groups,),
    )
    return {(str(row[0]), str(row[1])) for row in cursor.fetchall()}


def usage_day(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.fromisoformat(str(value)).date()


def payment_id_of(index: SourceCardIndex, source: Optional[str], usage_date) -> Optional[str]:
    card = index.card_or_none(source)
    if card is None or usage_date is None:
        return None
    try:
        return payment_context(card, usage_day(usage_date)).payment_id
    except Refusal as refusal:

        if refusal.code != "outside_billing_period":
            raise
        return None


def refuse_paid_months(payment_ids: Iterable[str]) -> NoReturn:


    logger.warning("paid_month_write_refused payment_ids=%s", ",".join(sorted(set(payment_ids))))
    raise Refusal("period_closed")


def warn_skipped(payment_ids: Iterable[str], count: int) -> None:
    if count:
        logger.warning(
            "paid_month_new_rows_skipped count=%d payment_ids=%s",
            count,
            ",".join(sorted(set(payment_ids))),
        )
