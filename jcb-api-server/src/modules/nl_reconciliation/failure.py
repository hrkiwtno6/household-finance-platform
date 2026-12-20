

from __future__ import annotations


class ApplicationFailedError(RuntimeError):

    def __init__(self, stage: str, *, sqlstate: str | None = None, constraint: str | None = None) -> None:
        super().__init__(f"the application failed at {stage}")
        self.stage = stage
        self.sqlstate = sqlstate
        self.constraint = constraint
