

from __future__ import annotations


EXPENSE_FALLBACK = "uncategorized"


def _cashflow_groups(catalog_rows: list[dict]) -> dict[str, str]:


    return {row["key"]: row["cashflow_group"] for row in catalog_rows}


def _fallback(key: str, groups: dict[str, str]) -> dict[str, str]:
    if key not in groups:
        raise ValueError(f"category_catalog に受け皿のキー {key} が無い")
    return {"category": key, "cashflow_group": groups[key]}


def build_rules_config(rule_rows: list[dict], catalog_rows: list[dict]) -> dict:


    groups = _cashflow_groups(catalog_rows)
    rules = []
    for row in sorted(rule_rows, key=lambda item: (item.get("sort_order", 0), item["merchant_contains"])):
        category = row["category"]
        if category not in groups:
            raise ValueError(
                f"ルール「{row['merchant_contains']}」が catalog に無いキー {category} を指している"
            )
        rules.append({
            "merchant_contains": row["merchant_contains"],
            "category": category,
            "cashflow_group": groups[category],
        })
    return {
        "rules": rules,
        "defaults": {"expense": _fallback(EXPENSE_FALLBACK, groups)},


        "cashflow_groups": dict(groups),
    }


def build_embedding_config(base: dict, example_rows: list[dict], catalog_rows: list[dict]) -> dict:


    groups = _cashflow_groups(catalog_rows)
    by_key: dict[str, list[str]] = {}
    for row in example_rows:
        by_key.setdefault(row["key"], []).append(row["example"])

    categories = []
    for row in base.get("categories", []):
        examples = by_key.get(row["key"])
        if not examples:
            continue
        candidate = dict(row)
        candidate["examples"] = examples
        if row["key"] in groups:
            candidate["cashflow_group"] = groups[row["key"]]
        categories.append(candidate)

    config = dict(base)
    config["categories"] = categories
    return config
