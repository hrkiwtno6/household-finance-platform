from __future__ import annotations


def access_predicate(
    *,
    user: str,
    group: str,
    table: str = "",
    include_shared: bool,
    many_users: bool = False,
) -> str:


    prefix = f"{table}." if table else ""
    own_rows = (
        f"{prefix}personal_user_id = ANY({user})" if many_users else f"{prefix}personal_user_id = {user}"
    )
    if not include_shared:


        return f"({prefix}group_id = {group} AND {own_rows} AND COALESCE({prefix}scope, '') <> 'shared')"
    return f"({prefix}group_id = {group} AND ({prefix}scope = 'shared' OR {own_rows}))"


def household_row_predicate(*, group: str, table: str = "") -> str:


    prefix = f"{table}." if table else ""
    return f"{prefix}group_id = {group}"
