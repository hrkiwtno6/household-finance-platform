from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import Callable

from core.config import load_mapping


def merchant_key_function(root: Path) -> Callable[[str], str]:


    return partial(normalize_merchant, alias_config=load_mapping("merchant_aliases", root))


def normalize_merchant(value: str, alias_config: dict) -> str:
    merchant = " ".join(value.strip().split())
    for prefix in alias_config.get("strip_prefixes", []):
        if merchant.upper().startswith(prefix.upper() + " "):
            merchant = merchant[len(prefix) :].strip()
    for suffix in alias_config.get("strip_suffixes", []):
        if merchant.upper().endswith(" " + suffix.upper()):
            merchant = merchant[: -(len(suffix) + 1)].strip()
    upper = merchant.upper()
    for rule in alias_config.get("aliases", []):
        token = rule.get("contains", "")
        if token and token.upper() in upper:
            return rule["merchant_name"]
    return merchant
