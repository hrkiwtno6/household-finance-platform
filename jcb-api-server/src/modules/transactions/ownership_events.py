

from __future__ import annotations

from typing import Iterable


OwnershipState = tuple[str, "str | None", "str | None"]


def lock_ownership(
    cursor,
    *,
    transaction_ids: Iterable[str] | None = None,
    row_ids: Iterable[int] | None = None,
) -> list[OwnershipState]:
    if (transaction_ids is None) == (row_ids is None):
        raise ValueError("name the rows by transaction_ids or by row_ids")
    if transaction_ids is not None:
        column, cast, keys = "transaction_id", "text[]", list(transaction_ids)
    else:
        column, cast, keys = "id", "bigint[]", [int(value) for value in row_ids]
    if not keys:
        return []
    cursor.execute(
        f"""
        SELECT transaction_id, scope, personal_user_id
        FROM transaction_details
        WHERE {column} = ANY(%s::{cast})
        FOR UPDATE
        """,
        (keys,),
    )
    return [(row[0], row[1], row[2]) for row in cursor.fetchall()]


def record_ownership_moves(cursor, before: list[OwnershipState], *, group_id: str, actor_user_id: str) -> None:


    if not before:
        return
    transaction_ids, scopes, owners = (list(column) for column in zip(*before))
    cursor.execute(
        """
        INSERT INTO transaction_ownership_events
            (group_id, transaction_id, actor_user_id, from_scope, from_owner, to_scope, to_owner)
        SELECT %s, td.transaction_id, %s, b.scope, b.owner, td.scope, td.personal_user_id
        FROM unnest(%s::text[], %s::text[], %s::text[]) AS b (transaction_id, scope, owner)
        JOIN transaction_details AS td ON td.transaction_id = b.transaction_id
        WHERE td.scope IS NOT NULL
          AND (td.scope, CASE WHEN td.scope = 'personal' THEN td.personal_user_id END)
              IS DISTINCT FROM (b.scope, CASE WHEN b.scope = 'personal' THEN b.owner END)
        """,
        (group_id, actor_user_id, transaction_ids, scopes, owners),
    )
