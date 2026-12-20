from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from core.models import StagingTransaction


class Parser(ABC):
    @abstractmethod
    def parse(self, path: Path, source_definition: dict[str, Any]) -> list[StagingTransaction]:
        raise NotImplementedError
