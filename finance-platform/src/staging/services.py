from __future__ import annotations

from core.models import StagingTransaction


def validate_required_fields(records: list[StagingTransaction]) -> None:
    for record in records:
        missing = [
            field
            for field in ("occurred_at_raw", "merchant_raw", "amount_raw")
            if not getattr(record, field)
        ]
        if missing:
            raise ValueError(f"{record.source_record_id} missing fields: {', '.join(missing)}")
