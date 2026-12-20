from __future__ import annotations

from collections.abc import Iterable

from core.models import CanonicalTransaction


def deduplicate(records: Iterable[CanonicalTransaction]) -> list[CanonicalTransaction]:
    seen: set[str] = set()
    unique: list[CanonicalTransaction] = []
    for record in records:
        if record.transaction_id in seen:
            continue
        seen.add(record.transaction_id)
        unique.append(record)
    return unique
