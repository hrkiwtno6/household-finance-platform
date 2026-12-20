from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel

GrantStatus = Literal["disabled", "pending", "enabled"]
GrantAction = Literal["request", "approve", "reject", "cancel", "disable"]


class GroupMemberDisplayItem(BaseModel):


    user_id: str
    display_name: str
    outgoing_status: GrantStatus
    incoming_status: GrantStatus


    requested_by: Optional[str] = None
    approver_user_id: Optional[str] = None
    requested_at: Optional[datetime] = None
    decided_at: Optional[datetime] = None
    available_actions: List[GrantAction] = []


class GroupDisplaySettingsItem(BaseModel):


    show_shared: bool
    self_user_id: str
    members: List[GroupMemberDisplayItem] = []


class GroupDisplaySettingsPatchRequest(BaseModel):


    show_shared: bool
