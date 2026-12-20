from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel


class PaymentScheduleParticipant(BaseModel):
    user_id: str
    group_id: str
    display_name: str
    avatar_url: Optional[str] = None


class PaymentScheduleParticipants(BaseModel):


    me: PaymentScheduleParticipant
    others: List[PaymentScheduleParticipant] = []


class PaymentScheduleDepositInstruction(BaseModel):


    person: str
    label: str
    shared_amount: int
    personal_amount: int


    advance_amount: int = 0
    required_amount: int


class PaymentScheduleRentShare(BaseModel):
    user_id: str

    ratio_bp: int
    amount: int


class PaymentScheduleRent(BaseModel):

    property_id: str
    property_name: str
    rent_amount: int
    shares: List[PaymentScheduleRentShare]


class PaymentScheduleItem(BaseModel):
    payment_id: str


    kind: Literal["card", "rent"] = "card"
    rent: Optional[PaymentScheduleRent] = None
    card_id: str
    card_name: str
    withdrawal_date: str
    account_name: str
    account_alias: str
    shared_total: int
    personal_total: int
    required_total: int
    transaction_count: int
    status: Literal["paid", "unpaid"]
    schedule_status: Literal["completed", "overdue", "soon", "upcoming", "unconfirmed"]
    deposit_instructions: List[PaymentScheduleDepositInstruction]


class PaymentScheduleMonth(BaseModel):
    month: str
    payments: List[PaymentScheduleItem]


class PaymentScheduleResponse(BaseModel):
    generated_at: str
    participants: PaymentScheduleParticipants
    months: List[PaymentScheduleMonth]
