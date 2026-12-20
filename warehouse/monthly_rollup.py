from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from core.models import CanonicalTransaction


def build_monthly_cashflow(records: list[CanonicalTransaction]) -> list[dict]:
    grouped: dict[tuple[str, str, str], dict] = defaultdict(
        lambda: {"amount": Decimal("0"), "transaction_count": 0}
    )
    for record in records:
        key = (record.occurred_at.strftime("%Y-%m"), record.cashflow_group, record.category)
        grouped[key]["amount"] += record.amount
        grouped[key]["transaction_count"] += 1

    rows = []
    for (month, cashflow_group, category), values in sorted(grouped.items()):
        rows.append(
            {
                "month": month,
                "cashflow_group": cashflow_group,
                "category": category,
                "amount": str(values["amount"]),
                "transaction_count": values["transaction_count"],
            }
        )
    return rows
