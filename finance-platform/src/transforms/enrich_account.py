from __future__ import annotations


def account_from_source_definition(source_definition: dict) -> dict:
    account = source_definition.get("account", {})
    return {
        "account_id": account.get("account_id", source_definition["source"]),
        "account_name": account.get("account_name", source_definition["source"]),
        "account_type": account.get("account_type", "unknown"),
        "institution": account.get("institution", "unknown"),
    }
