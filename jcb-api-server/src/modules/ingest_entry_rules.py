

from __future__ import annotations

from typing import Any


def build_entry_rules(rule_rows: list[dict]) -> dict[str, list[dict[str, Any]]]:


    built: dict[str, list[dict[str, Any]]] = {}
    for row in sorted(rule_rows, key=lambda item: (item["source"], item.get("sort_order", 0),
                                                   item["entry_contains"])):
        rule: dict[str, Any] = {"contains": row["entry_contains"]}
        if row.get("fixed_amount") is not None:
            rule["amount"] = int(row["fixed_amount"])
        built.setdefault(row["source"], []).append(rule)
    return built
