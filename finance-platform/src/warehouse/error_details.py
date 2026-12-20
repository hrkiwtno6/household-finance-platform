from __future__ import annotations

from collections import Counter
from decimal import Decimal

from core.models import CanonicalTransaction


def refund_match_key(record: CanonicalTransaction) -> tuple[str, str, str, str, Decimal, str]:
    return (
        record.source,
        record.account_id,
        record.occurred_at.strftime("%Y-%m"),
        record.merchant_name,
        abs(record.amount),
        record.currency,
    )


def find_unmatched_refunds(records: list[CanonicalTransaction]) -> list[dict]:
    charges = Counter(refund_match_key(record) for record in records if record.amount < 0)
    errors: list[dict] = []

    for record in records:
        if record.amount <= 0 or record.cashflow_group == "income":
            continue

        key = refund_match_key(record)
        if charges[key] > 0:
            charges[key] -= 1
            continue

        errors.append(
            {
                "reason": "unmatched_refund",
                "message": "Positive refund-like transaction has no matching negative transaction.",
                "transaction": record.to_dict(),
                "match_key": {
                    "source": record.source,
                    "account_id": record.account_id,
                    "occurred_month": record.occurred_at.strftime("%Y-%m"),
                    "merchant_name": record.merchant_name,
                    "amount_abs": str(abs(record.amount)),
                    "currency": record.currency,
                },
            }
        )

    return errors


def valid_for_cashflow(records: list[CanonicalTransaction]) -> list[CanonicalTransaction]:
    unmatched_ids = {
        error["transaction"]["transaction_id"] for error in find_unmatched_refunds(records)
    }
    return [record for record in records if record.transaction_id not in unmatched_ids]
