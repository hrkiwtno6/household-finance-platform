from __future__ import annotations

from decimal import Decimal

from classification.cashflow_classifier import default_cashflow


def match_rule(merchant_name: str, rules_config: dict) -> dict | None:
    merchant_upper = merchant_name.upper()
    for rule in rules_config.get("rules", []):
        token = rule.get("merchant_contains", "")
        if token and token.upper() in merchant_upper:
            return rule
    return None


def classify(merchant_name: str, amount: Decimal, rules_config: dict) -> tuple[str, str]:
    rule = match_rule(merchant_name, rules_config)
    if rule:
        return rule["category"], rule["cashflow_group"]
    return default_cashflow(amount, rules_config)
