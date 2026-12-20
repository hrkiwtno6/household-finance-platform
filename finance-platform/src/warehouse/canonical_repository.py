from __future__ import annotations

from pathlib import Path

from core.models import CanonicalTransaction
from core.utils import write_jsonl


class CanonicalRepository:
    def __init__(self, export_dir: Path) -> None:
        self.export_dir = export_dir

    def save_batch(
        self, source: str, records: list[CanonicalTransaction], batch_id: str | None = None
    ) -> Path:
        suffix = f"_{batch_id}" if batch_id else ""
        path = self.export_dir / f"{source}{suffix}_canonical.jsonl"
        write_jsonl(path, [record.to_dict() for record in records])
        return path

    def save_batches(self, batches):
        return [self.save_batch(source, records, batch_id) for source, records, batch_id in batches]
