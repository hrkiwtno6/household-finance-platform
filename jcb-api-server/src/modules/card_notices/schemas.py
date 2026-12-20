

from __future__ import annotations

import re
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_LINE_BREAK = re.compile(r"[\r\n]")


class CardNotice(BaseModel):

    model_config = ConfigDict(extra="forbid", strict=True)

    package: str = Field(min_length=1, max_length=200)
    notification_key: str = Field(min_length=1, max_length=500)

    posted_at: int
    title: Optional[str] = Field(default=None, max_length=500)
    text: Optional[str] = Field(default=None, max_length=2000)
    big_text: Optional[str] = Field(default=None, max_length=4000)

    @field_validator("package", "notification_key")
    @classmethod
    def _one_plain_line(cls, value: str) -> str:
        if _CONTROL.search(value):
            raise ValueError("a control character")
        return value

    @field_validator("title")
    @classmethod
    def _title_is_one_line(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and _LINE_BREAK.search(value):
            raise ValueError("a line break")
        return value

    @model_validator(mode="after")
    def _says_something(self) -> "CardNotice":
        if not any(value and value.strip() for value in (self.title, self.text, self.big_text)):
            raise ValueError("a notice with no text")
        return self
