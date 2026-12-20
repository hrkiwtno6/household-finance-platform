from __future__ import annotations

from collections import Counter

from core.models import CanonicalTransaction


def recurring_merchants(records: list[CanonicalTransaction], minimum_occurrences: int = 3) -> list[str]:
    counts = Counter(record.merchant_name for record in records)
    return [merchant for merchant, count in counts.items() if count >= minimum_occurrences]
