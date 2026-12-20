from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from core.models import CanonicalTransaction


def apply_overrides(record: CanonicalTransaction, overrides: dict[str, dict]) -> CanonicalTransaction:
    override = overrides.get(record.transaction_id)
    if not override:
        return record
    occurred_at = override.get("occurred_at", record.occurred_at)
    if isinstance(occurred_at, str):
        if "T" in occurred_at or " " in occurred_at:
            occurred_at = datetime.fromisoformat(occurred_at)
        else:
            occurred_date = datetime.fromisoformat(f"{occurred_at}T00:00:00")
            occurred_at = datetime.combine(occurred_date.date(), record.occurred_at.time())
    amount = override.get("amount", record.amount)
    if isinstance(amount, str):
        amount = Decimal(amount)
    return CanonicalTransaction(
        **{
            **record.to_dict(),
            "occurred_at": occurred_at,
            "amount": amount,
            "merchant_name": override.get("merchant_name", record.merchant_name),
            "source": override.get("source", record.source),
            "category": override.get("category", record.category),
            "cashflow_group": override.get("cashflow_group", record.cashflow_group),
            "category_source": "manual",
            "category_score": 1.0,
            "needs_review": False,
            "scope": override.get("scope", record.scope),
        }
    )
