from __future__ import annotations

from pydantic import BaseModel


class ReceiptItem(BaseModel):
    receipt_id: str
    group_id: str
    owner_user_id: str

    object_name: str
    content_type: str
    byte_size: int
    content_sha256: str
    transaction_id: str | None = None


class ReceiptLineItem(BaseModel):


    line_number: int
    name: str
    amount: int
    category: str | None = None
    category_source: str | None = None
    ai_category: str | None = None
    ai_confidence: float | None = None
    ai_model: str | None = None
    ai_prompt_version: str | None = None
    confirmed_at: str | None = None
    memo: str | None = None


class ReceiptReading(BaseModel):

    receipt_id: str
    transaction_id: str
    merchant: str
    usage_date: str | None = None
    amount: int
    line_items: list[ReceiptLineItem]


class LineItemCorrection(BaseModel):
    line_number: int

    category: str | None = None
    memo: str | None = None


class ReceiptCorrectionRequest(BaseModel):
    corrections: list[LineItemCorrection]


class ReceiptCorrectionResult(BaseModel):
    receipt_id: str
    changed: int


class ReceiptRegistrationResult(BaseModel):
    receipt_id: str

    confirmed: int
