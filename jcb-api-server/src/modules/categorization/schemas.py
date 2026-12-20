from __future__ import annotations

from typing import List, Literal

from pydantic import BaseModel, Field

from src.modules.transactions.schemas import TransactionItem


class CategoryFeedbackRequest(BaseModel):
    status: Literal["success", "failure"]


class MerchantCategoryFeedbackItem(BaseModel):
    merchant_name: str
    merchant_normalized: str
    category: str
    status: Literal["success", "failure"]


MERCHANT_CATEGORY_FEEDBACK_BULK_MAX_ITEMS = 200


class MerchantCategoryFeedbackBulkRequest(BaseModel):
    items: List[MerchantCategoryFeedbackItem] = Field(
        min_length=1, max_length=MERCHANT_CATEGORY_FEEDBACK_BULK_MAX_ITEMS
    )


class MerchantCategoryFeedbackBulkResponse(BaseModel):
    items: List[TransactionItem]

