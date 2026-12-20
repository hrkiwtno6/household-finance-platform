

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

class NlFormatCheckResult(BaseModel):

    model_config = ConfigDict(extra="forbid")

    upload_id: str
    encoding: str
    byte_count: int
    row_count: int
    excluded_lines: int
    card_holder: str
    card_name: str
    checks: list[list[str]]
