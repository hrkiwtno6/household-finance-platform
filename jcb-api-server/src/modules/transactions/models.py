from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass(frozen=True)
class Transaction:
    id: int
    transaction_id: Optional[str]
    message_id: Optional[str]
    source: Optional[str]
    source_record_id: Optional[str]
    scope: Optional[str]
    usage_date: Optional[datetime]
    amount: int
    merchant: str
    is_edited: bool = False
    merchant_normalized: Optional[str] = None
    category: Optional[str] = None
    category_source: Optional[str] = None
    category_score: Optional[float] = None
    needs_review: bool = False
    category_feedback_status: Optional[str] = None
    category_feedback_updated_at: Optional[datetime] = None
    deleted: bool = False
    deleted_at: Optional[datetime] = None
    deletion_reason: Optional[str] = None
    settlement_status: Optional[str] = None
    settlement_override: Optional[str] = None


    advance_group_id: Optional[str] = None
    advance_payer_user_id: Optional[str] = None
    personal_user_id: Optional[str] = None


    advance_registered_by: Optional[str] = None


    advance_total: Optional[int] = None
    advance_members: Optional[list[dict]] = None


    merchant_learnable: bool = False


@dataclass(frozen=True)
class TransactionDraft:
    usage_date: datetime
    amount: int
    merchant: str
    category: Optional[str] = None
    scope: Optional[str] = None
    card_id: Optional[str] = None


    source: Optional[str] = None


@dataclass(frozen=True)
class MerchantLearning:


    group_id: str
    merchant_key: str
    category: str
    merchant_name: str
    actor_user_id: str


@dataclass(frozen=True)
class TransactionSummaryResult:
    items: list[Transaction]
    total: int
    count: int
    average: int


@dataclass(frozen=True)
class DashboardSummaryResult:
    scope: str
    month: str
    total: int
    previous_total: int
    difference: int
    count: int
    status: str


@dataclass(frozen=True)
class DashboardMonthlySummaryResult:
    month: str
    shared: DashboardSummaryResult
    personal: DashboardSummaryResult


@dataclass(frozen=True)
class CategoryMonthlyTotalResult:


    month: str
    scope: str | None
    category: str | None
    amount: int
    transaction_count: int
