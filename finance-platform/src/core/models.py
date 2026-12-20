from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class IngestedFile:
    file_id: str
    source: str
    original_filename: str
    checksum: str
    raw_path: str
    ingested_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["ingested_at"] = self.ingested_at.isoformat()
        return data


@dataclass(frozen=True)
class StagingTransaction:
    source: str
    source_record_id: str
    occurred_at_raw: str
    merchant_raw: str
    amount_raw: str
    payload: dict[str, Any] = field(default_factory=dict)
    owner_user_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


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

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["occurred_at"] = self.occurred_at.isoformat()
        data["amount"] = str(self.amount)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CanonicalTransaction":
        return cls(
            transaction_id=data["transaction_id"],
            source=data["source"],
            account_id=data["account_id"],
            account_name=data["account_name"],
            occurred_at=datetime.fromisoformat(data["occurred_at"]),
            merchant_name=data["merchant_name"],
            amount=Decimal(str(data["amount"])),
            currency=data["currency"],
            category=data["category"],
            cashflow_group=data["cashflow_group"],
            source_record_id=data["source_record_id"],
            category_source=data.get("category_source", "rule"),
            category_score=data.get("category_score"),
            needs_review=data.get("needs_review", False),
            scope=data.get("scope"),
            owner_user_id=data.get("owner_user_id"),
            settlement_status=data.get("settlement_status"),
        )
