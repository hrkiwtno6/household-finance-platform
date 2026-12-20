from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from src.domain.merchant_text import MAX_MERCHANT_LENGTH, validated_merchant


class AdvanceMemberItem(BaseModel):


    user_id: str
    amount: int


class TransactionItem(BaseModel):
    id: int
    transaction_id: Optional[str] = None
    message_id: Optional[str] = None
    source: Optional[str] = None
    source_record_id: Optional[str] = None
    scope: Optional[str] = None
    usage_date: Optional[datetime]
    amount: int
    merchant: str
    is_edited: bool = False
    merchant_normalized: Optional[str] = None
    category: Optional[str] = None
    category_source: Optional[str] = None
    category_score: Optional[float] = None


    card_id: Optional[str] = None
    card_label: Optional[str] = None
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
    advance_registered_by: Optional[str] = None


    personal_user_id: Optional[str] = None


    advance_total: Optional[int] = None
    advance_members: Optional[List[AdvanceMemberItem]] = None


    merchant_learnable: bool = False


MAX_STORED_AMOUNT = 2_147_483_647


class TransactionUpsertRequest(BaseModel):
    usage_date: datetime


    amount: int

    merchant: str = Field(min_length=1, max_length=MAX_MERCHANT_LENGTH)
    category: Optional[str] = None
    scope: Optional[Literal["shared", "personal"]] = None


    card_id: Optional[str] = None

    @field_validator("amount")
    @classmethod
    def validate_amount(cls, value: int) -> int:
        if value == 0:
            raise ValueError("amount must not be zero")
        if abs(value) > MAX_STORED_AMOUNT:
            raise ValueError("amount is out of the storable range")
        return value

    @field_validator("merchant", mode="before")
    @classmethod
    def validate_merchant(cls, value: object) -> str:
        return validated_merchant(value)


class TransactionOverrideRequest(TransactionUpsertRequest):


    remember_for_merchant: StrictBool = False


class TransactionSummary(BaseModel):
    items: List[TransactionItem]
    total: int
    count: int
    average: int


class DashboardSummaryItem(BaseModel):
    scope: Literal["shared", "personal"]
    month: str
    total: int
    previous_total: int
    difference: int
    count: int
    status: Literal["confirmed", "pending"]


class DashboardMonthlySummaryItem(BaseModel):
    month: str
    shared: DashboardSummaryItem
    personal: DashboardSummaryItem


class CategoryMonthlyTotalItem(BaseModel):


    month: str
    scope: Optional[Literal["shared", "personal"]] = None
    category: Optional[str] = None
    amount: int
    transaction_count: int


class SettlementOverrideRequest(BaseModel):


    override: Optional[Literal["include", "exclude"]] = None


class OverrideSaveResponse(BaseModel):
    transaction_id: str
    saved: bool


class TransactionOverrideBulkItem(TransactionUpsertRequest):
    transaction_id: str = Field(min_length=1)


TRANSACTION_OVERRIDE_BULK_MAX_ITEMS = 200


class TransactionOverrideBulkRequest(BaseModel):
    items: List[TransactionOverrideBulkItem] = Field(
        min_length=1, max_length=TRANSACTION_OVERRIDE_BULK_MAX_ITEMS
    )


class OverrideBulkSaveResponse(BaseModel):
    items: List[OverrideSaveResponse]


class IdempotencyRequestStatus(BaseModel):
    idempotency_key: str
    status: Literal["running", "completed"]
    transaction_id: Optional[str] = None
    saved: Optional[bool] = None


class RefileState(BaseModel):

    model_config = ConfigDict(extra="forbid")

    scope: Optional[Literal["shared", "personal"]]
    owner_user_id: str = Field(min_length=1)


class RefileTarget(BaseModel):

    model_config = ConfigDict(extra="forbid")

    scope: Literal["shared", "personal"]
    owner_user_id: Optional[str] = None

    @model_validator(mode="after")
    def _owner_goes_with_scope(self) -> "RefileTarget":
        if self.scope == "shared" and self.owner_user_id is not None:
            raise ValueError("a row moved to shared names no owner")
        if self.scope == "personal" and not self.owner_user_id:
            raise ValueError("a row moved to personal names its owner")
        return self


class RefileItem(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    transaction_id: str = Field(min_length=1)
    from_: RefileState = Field(alias="from")
    to: RefileTarget


class RefileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: List[RefileItem] = Field(min_length=1, max_length=TRANSACTION_OVERRIDE_BULK_MAX_ITEMS)

    @model_validator(mode="after")
    def _one_move_per_row(self) -> "RefileRequest":
        ids = [item.transaction_id for item in self.items]
        if len(set(ids)) != len(ids):
            raise ValueError("a row is named more than once")
        return self


class RefileResultItem(BaseModel):
    transaction_id: str
    scope: Optional[str] = None
    owner_user_id: Optional[str] = None
    changed: bool


class RefileResponse(BaseModel):
    items: List[RefileResultItem]
