

from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime
from decimal import Decimal

from psycopg2.extras import RealDictCursor

from src.infrastructure.postgres import postgres_connection


class CanonicalProjectionInputMissingError(LookupError):
    pass


class PostgresCanonicalProjectionReader:
    def __init__(self, connection_factory=postgres_connection):
        self._connection_factory = connection_factory

    def canonical_rows_for_messages(
        self, *, owner_user_id: str, group_id: str, message_ids: list[str]
    ) -> list[dict]:
        self._require_owner(owner_user_id, group_id)
        requested = sorted(set(message_ids))
        if not requested:
            return []


        rows = self._fetchall(
            """
            SELECT transaction_id, owner_user_id, source, source_record_id,
                   account_id, account_name, occurred_at, merchant_name, amount, currency
            FROM canonical_transactions
            WHERE owner_user_id = %s
              AND group_id = %s
              AND (
                    source_record_id = ANY(%s)
                 OR regexp_replace(source_record_id, '-[0-9]+$', '') = ANY(%s)
              )
            ORDER BY source, source_record_id, transaction_id
            """,
            (owner_user_id, group_id, requested, requested),
        )
        present = {
            message_id
            for row in rows
            for message_id in requested
            if row["source_record_id"] == message_id
            or row["source_record_id"].startswith(f"{message_id}-")
            and row["source_record_id"][len(message_id) + 1:].isdigit()
        }
        missing = sorted(set(requested) - present)
        if missing:
            raise CanonicalProjectionInputMissingError(
                "canonical_transactions has no row for message id(s): " + ", ".join(missing)
            )
        return rows

    def canonical_rows_for_account(
        self, *, owner_user_id: str, group_id: str, account_id: str
    ) -> list[dict]:


        self._require_owner(owner_user_id, group_id)
        if not account_id:
            raise ValueError("account_id is required")
        return self._fetchall(
            """
            SELECT transaction_id, owner_user_id, source, source_record_id,
                   account_id, account_name, occurred_at, merchant_name, amount, currency
            FROM canonical_transactions
            WHERE owner_user_id = %s
              AND group_id = %s
              AND account_id = %s
              AND superseded_at IS NULL
            ORDER BY occurred_at, source, source_record_id
            """,
            (owner_user_id, group_id, account_id),
        )

    def canonical_owners_for(self, transaction_ids: list[str]) -> dict[str, str]:


        if not transaction_ids:
            return {}
        rows = self._fetchall(
            """
            SELECT transaction_id, owner_user_id
            FROM canonical_transactions
            WHERE transaction_id = ANY(%s)
            """,
            (list(transaction_ids),),
        )
        return {str(row["transaction_id"]): str(row["owner_user_id"]) for row in rows}

    def category_merchant_rules(self, *, group_id: str) -> list[dict]:
        if not group_id:
            raise ValueError("group_id is required")
        return self._fetchall(
            """
            SELECT merchant_contains, category, sort_order
            FROM category_merchant_rules
            WHERE group_id = %s AND active = true
            ORDER BY sort_order, merchant_contains
            """,
            (group_id,),
        )

    def category_examples(self, *, group_id: str) -> list[dict]:
        if not group_id:
            raise ValueError("group_id is required")
        return self._fetchall(
            """
            SELECT key, example
            FROM category_examples
            WHERE group_id = %s
            ORDER BY key, example
            """,
            (group_id,),
        )

    def category_catalog_rows(self, *, group_id: str) -> list[dict]:
        if not group_id:
            raise ValueError("group_id is required")
        return self._fetchall(
            """
            SELECT key, cashflow_group
            FROM category_catalog
            WHERE group_id = %s AND active = true
            ORDER BY key
            """,
            (group_id,),
        )

    def ingest_entry_rules(self, *, group_id: str) -> list[dict]:


        if not group_id:
            raise ValueError("group_id is required")
        return self._fetchall(
            """
            SELECT source, entry_contains, fixed_amount, sort_order
            FROM ingest_entry_rules
            WHERE group_id = %s AND active = true
            ORDER BY source, sort_order, entry_contains
            """,
            (group_id,),
        )

    def category_feedback_rows(self, *, group_id: str) -> list[dict]:
        if not group_id:
            raise ValueError("group_id is required")


        return self._fetchall(
            """
            SELECT cf.merchant_name, cf.merchant_normalized, cf.category, cf.status, cf.updated_at
            FROM category_feedback AS cf
            JOIN category_catalog AS cc
              ON cc.group_id = cf.group_id AND cc.key = cf.category AND cc.active
            WHERE cf.group_id = %s
            ORDER BY cf.merchant_normalized, cf.category, cf.updated_at
            """,
            (group_id,),
        )

    def _fetchall(self, query: str, params: tuple) -> list[dict]:
        resource = self._connection_factory()
        context = resource if hasattr(resource, "__enter__") else nullcontext(resource)
        with context as connection:
            cursor = connection.cursor(cursor_factory=RealDictCursor)
            cursor.execute(query, params)
            return [self._plain(dict(row)) for row in cursor.fetchall()]

    @staticmethod
    def _plain(row: dict) -> dict:
        return {
            key: value.isoformat() if isinstance(value, datetime)
            else str(value) if isinstance(value, Decimal)
            else value
            for key, value in row.items()
        }

    @staticmethod
    def _require_owner(owner_user_id: str, group_id: str) -> None:
        if not owner_user_id or not group_id:
            raise ValueError("owner_user_id and group_id are required")
