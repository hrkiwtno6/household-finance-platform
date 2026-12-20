from __future__ import annotations

from src.domain.refusals import Refusal


class CategoryNotFoundError(LookupError):
    pass


COLUMNS = "key, label, COALESCE(emoji, '') AS emoji, cashflow_group, active"


def _item(row) -> dict:
    return {
        "key": row[0],
        "label": row[1],
        "emoji": row[2],
        "cashflow_group": row[3],
        "active": row[4],
    }


class PostgresCategoryCatalogRepository:


    def __init__(self, conn):
        self.conn = conn

    def list_all(self, *, group_id: str) -> list[dict]:
        cursor = self.conn.cursor()
        cursor.execute(
            f"""
            SELECT {COLUMNS}
            FROM category_catalog
            WHERE group_id = %s
            -- The catalog is a list a person reads top to bottom. A row that
            -- never got a position sorts after the ones that have one, rather
            -- than jumping to the front as NULL would.
            ORDER BY sort_order NULLS LAST, key
            """,
            (group_id,),
        )
        return [_item(row) for row in cursor.fetchall()]

    def create(self, *, group_id: str, key: str, label: str, emoji: str, cashflow_group: str, active: bool) -> dict:
        cursor = self.conn.cursor()
        cursor.execute(
            f"""
            INSERT INTO category_catalog
                (group_id, key, label, emoji, cashflow_group, active, sort_order)
            VALUES (
                %s, %s, %s, %s, %s, %s,
                (SELECT COALESCE(MAX(sort_order), -1) + 1 FROM category_catalog WHERE group_id = %s)
            )
            -- DO NOTHING, never DO UPDATE: a second POST of a key the
            -- household already has is a mistake to report, not a silent
            -- overwrite of the label somebody chose.
            ON CONFLICT (group_id, key) DO NOTHING
            RETURNING {COLUMNS}
            """,
            (group_id, key, label, emoji, cashflow_group, active, group_id),
        )
        row = cursor.fetchone()
        if row is None:


            raise Refusal("category_exists")
        return _item(row)

    def update(
        self,
        *,
        group_id: str,
        key: str,
        label: str | None,
        emoji: str | None,
        cashflow_group: str | None,
        active: bool | None,
    ) -> dict:
        cursor = self.conn.cursor()
        cursor.execute(
            f"""
            UPDATE category_catalog
            SET label = COALESCE(%s, label),
                emoji = COALESCE(%s, emoji),
                cashflow_group = COALESCE(%s, cashflow_group),
                active = COALESCE(%s, active),
                updated_at = current_timestamp
            WHERE group_id = %s AND key = %s
            RETURNING {COLUMNS}
            """,
            (label, emoji, cashflow_group, active, group_id, key),
        )
        row = cursor.fetchone()
        if row is None:
            raise CategoryNotFoundError(key)
        return _item(row)

    def delete(self, *, group_id: str, key: str) -> None:
        cursor = self.conn.cursor()
        cursor.execute(
            "DELETE FROM category_catalog WHERE group_id = %s AND key = %s RETURNING key",
            (group_id, key),
        )
        if cursor.fetchone() is None:
            raise CategoryNotFoundError(key)
