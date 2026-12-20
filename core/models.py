from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class CanonicalTransaction:
    transaction_id: str
    source: str
    account_id: str
    account_name: str
    occurred_at: datetime
    merchant_name: str
    amount: Decimal
    currency: str
    category: str
    cashflow_group: str
    source_record_id: str
    category_source: str = "rule"
    category_score: float | None = None
    needs_review: bool = False
    scope: str | None = None
    owner_user_id: str | None = None
    settlement_status: str | None = None
