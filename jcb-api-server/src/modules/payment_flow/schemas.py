from typing import Literal

from pydantic import BaseModel


class PaymentCardOption(BaseModel):


    card_id: str
    label: str
    display_name: str
    is_default: bool


class PaymentStatusItem(BaseModel):
    payment_id: str
    status: Literal["paid", "unpaid"]
    updated_at: str


class PaymentStatusUpdateRequest(BaseModel):
    status: Literal["paid", "unpaid"]
