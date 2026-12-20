from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from src.domain.merchant_text import MAX_MERCHANT_LENGTH, validated_merchant

MAX_TRANSACTION_AMOUNT = 999_999


class ManualTransactionCreateRequest(BaseModel):


    card_id: Optional[str] = None
    usage_date: datetime
    amount: int = Field(gt=0, le=MAX_TRANSACTION_AMOUNT)
    merchant: str = Field(min_length=1, max_length=MAX_MERCHANT_LENGTH)

    @field_validator("merchant", mode="before")
    @classmethod
    def validate_merchant(cls, value: str) -> str:
        return validated_merchant(value)
    category: Optional[str] = None
    scope: Literal["shared", "personal"]


    is_advance: bool = False
    advance_payer_user_id: Optional[str] = None

    @model_validator(mode="after")
    def advance_names_its_payer(self):


        if self.is_advance and not self.advance_payer_user_id:
            raise ValueError("advance_payer_user_id is required when is_advance is set")
        if not self.is_advance and self.advance_payer_user_id:
            raise ValueError("advance_payer_user_id needs is_advance")
        return self


class ManualTransactionUpdateRequest(BaseModel):
    card_id: Optional[str] = None
    usage_date: Optional[datetime] = None
    amount: Optional[int] = Field(default=None, gt=0, le=MAX_TRANSACTION_AMOUNT)
    merchant: Optional[str] = Field(default=None, min_length=1, max_length=MAX_MERCHANT_LENGTH)

    @field_validator("merchant", mode="before")
    @classmethod
    def validate_merchant(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else validated_merchant(value)
    category: Optional[str] = None
    scope: Optional[Literal["shared", "personal"]] = None

    @model_validator(mode="after")
    def require_change(self):
        if not self.model_fields_set:
            raise ValueError("At least one field is required")
        for field_name in ("card_id", "usage_date", "amount", "merchant", "scope"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null")
        return self


class ManualTransactionItem(BaseModel):
    transaction_id: str

    card_id: Optional[str] = None
    payment_id: Optional[str] = None
    usage_date: datetime
    amount: int
    merchant: str
    category: Optional[str] = None
    scope: Optional[Literal["shared", "personal"]] = None
    source: str
    is_manual: bool = True
    manual_revision: int
    manual_fields: List[str]
    last_changed_fields: List[str]
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    deleted: bool = False
    deleted_at: Optional[datetime] = None


    advance_group_id: Optional[str] = None
    advance_payer_user_id: Optional[str] = None


class ManualTransactionAuditItem(BaseModel):
    event_id: str
    transaction_id: str
    event_type: Literal["created", "updated", "deleted"]
    revision: int
    changed_fields: List[str]
    before: Optional[Dict[str, Any]] = None
    after: Dict[str, Any]
    changed_at: datetime
