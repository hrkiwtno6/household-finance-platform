from __future__ import annotations

from decimal import Decimal


def default_cashflow(amount: Decimal, rules_config: dict) -> tuple[str, str]:


    del amount
    default = expense_default(rules_config)
    return default["category"], default["cashflow_group"]


def expense_default(rules_config: dict) -> dict[str, str]:
    default = rules_config.get("defaults", {}).get("expense", {})
    return {
        "category": default.get("category", "uncategorized"),
        "cashflow_group": default.get("cashflow_group", "variable_expense"),
    }
