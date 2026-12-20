

from __future__ import annotations

UNCATEGORIZED = "uncategorized"


def split_amount_by_line_items(*, amount: int, items: list[dict]) -> dict[str, int]:


    if not items:
        return {}

    weights = _weights(items)
    total_weight = sum(weights.values())
    if total_weight <= 0:
        weights = {category: 1 for category in weights}
        total_weight = len(weights)


    ordered = sorted(weights.items(), key=lambda pair: (-pair[1], pair[0]))
    split: dict[str, int] = {}
    assigned = 0
    for category, weight in ordered[1:]:
        share = amount * weight // total_weight
        split[category] = share
        assigned += share


    head = ordered[0][0]
    split[head] = amount - assigned
    return split


def _weights(items: list[dict]) -> dict[str, int]:
    weights: dict[str, int] = {}
    for item in items:
        category = item.get("category") or UNCATEGORIZED
        weights[category] = weights.get(category, 0) + max(int(item.get("amount") or 0), 0)
    return weights
