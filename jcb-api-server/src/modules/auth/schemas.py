from __future__ import annotations

from typing import Optional

from pydantic import BaseModel


class AuthenticatedUserItem(BaseModel):
    user_id: str
    email: str
    google_sub: Optional[str] = None
    group_id: Optional[str] = None
    display_name: str
    avatar_image_base64: Optional[str] = None


class DevAuthUserItem(BaseModel):
    user_id: str
    email: str
    group_id: Optional[str] = None
    display_name: str
