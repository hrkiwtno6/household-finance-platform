from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from src.security import avatar_image


class UserProfileItem(BaseModel):


    display_name: str
    group_name: str
    user_name: str
    icon_image_base64: Optional[str] = None
    user_icon_image_base64: Optional[str] = None
    updated_at: Optional[datetime] = None


class UserProfilePatchRequest(BaseModel):
    display_name: Optional[str] = Field(default=None, min_length=1)
    group_name: Optional[str] = Field(default=None, min_length=1)
    icon_image_base64: Optional[str] = None


    @field_validator("icon_image_base64", mode="before")
    @classmethod
    def require_an_avatar(cls, value):
        if not avatar_image.accepts(value):
            raise ValueError("not an avatar this accepts")
        return value

    @model_validator(mode="after")
    def require_change(self):
        if not self.model_fields_set:
            raise ValueError("At least one field is required")
        for field_name in ("display_name", "group_name"):
            if field_name in self.model_fields_set and getattr(self, field_name) is not None:
                value = getattr(self, field_name).strip()
                if not value:
                    raise ValueError(f"{field_name} cannot be blank")
                setattr(self, field_name, value)
        return self
