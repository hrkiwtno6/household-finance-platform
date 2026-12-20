from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    provider: Literal["codex", "gemini"]
    message: str = Field(min_length=1)


class ChatResponse(BaseModel):
    provider: Literal["codex", "gemini"]
    model: str
    response: str
