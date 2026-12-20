from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class AdvanceConvertRequest(BaseModel):

    payer_user_id: str = Field(min_length=1)


class AdvanceGroupItem(BaseModel):


    advance_group_id: str
    group_id: str
    payer_user_id: str
    total_amount: int
    member_count: int
    row_count: int
    source_transaction_id: Optional[str] = None
    registered_by: str
    registered_at: Optional[datetime] = None
