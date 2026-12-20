

from __future__ import annotations

import copy
from typing import Any

WHITELIST_OPTION = "allowed_entries"


def source_definition_with_entry_rules(
    source_definition: dict[str, Any],
    entry_rules: dict[str, list[dict[str, Any]]] | None,
) -> dict[str, Any]:


    if entry_rules is None:
        return source_definition
    options = source_definition.get("options", {})
    if WHITELIST_OPTION not in options:
        return source_definition

    applied = copy.deepcopy(source_definition)
    applied["options"][WHITELIST_OPTION] = entry_rules.get(source_definition["source"], [])
    return applied
