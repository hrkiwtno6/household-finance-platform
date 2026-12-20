from __future__ import annotations

from datetime import date, datetime
from typing import Protocol

from psycopg2.extras import RealDictCursor, execute_values

from src.domain.calendar_months import shift_month
from src.domain.refusals import Refusal
from src.domain.shares import AdvanceRefusedError
from src.infrastructure.household_write_lock import REQUEST_WAIT_MS, acquire_household_write_lock
from src.infrastructure.origin_stamp import OriginStampError, stamp_rows_named
from src.modules.payment_flow.paid_months import (
    REFUSE_NEW_ROWS,
    PaidMonthRule,
    paid_payment_ids,
    payment_id_of,
    refuse_paid_months,
    warn_skipped,
)
from src.modules.transactions.models import MerchantLearning, Transaction, TransactionDraft
from src.modules.transactions.ownership_events import lock_ownership, record_ownership_moves
from src.security.access_predicate import access_predicate, household_row_predicate
from src.modules.transactions.line_item_share import split_amount_by_line_items


from src.domain.advance_sql import IS_AN_ADVANCE_SQL, NOT_AN_ADVANCE_SQL


SAME_SIGN_SQL = "SIGN(amount) * SIGN(%s::bigint) >= 0"


class WindowChangedError(RuntimeError):
    pass


class RefileRowNotFoundError(LookupError):
    pass


class RowWithoutOwnerError(ValueError):
    pass


def stored_row(conn, transaction_id: str, *, group_id: str) -> dict | None:
    cursor = conn.cursor(cursor_factory=RealDictCursor)
    cursor.execute(
        """
        SELECT transaction_id, source, usage_date AS occurred_at, amount,
               merchant AS merchant_name, category, scope, personal_user_id, group_id,
               COALESCE(deleted, FALSE) AS deleted, deleted_at, created_at,
               advance_group_id, advance_payer_user_id
        FROM transaction_details
        WHERE transaction_id = %s AND group_id = %s
        """,
        (transaction_id, group_id),
    )
    row = cursor.fetchone()
    return dict(row) if row is not None else None


def bundle_rows_remain(conn, advance_group_id: str, *, group_id: str) -> bool:


    cursor = conn.cursor()
    cursor.execute(
        "SELECT 1 FROM transaction_details WHERE advance_group_id = %s AND group_id = %s LIMIT 1",
        (advance_group_id, group_id),
    )
    return cursor.fetchone() is not None


class TransactionRepository(Protocol):
    def list_all(
        self,
        *,
        scope: str | None = None,
        month: date | None = None,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> list[Transaction]:
        ...

    def list_all_between(
        self,
        *,
        start_month: date,
        end_month: date,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> list[Transaction]:
        ...

    def get(
        self,
        row_id: int,
        *,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> Transaction | None:
        ...

    def get_by_transaction_id(
        self,
        transaction_id: str,
        *,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> Transaction | None:
        ...

    def list_monthly_cashflow_between(
        self,
        *,
        start_month: date,
        end_month: date,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> list[dict]:
        ...

    def list_category_monthly_totals_between(
        self,
        *,
        start_month: date,
        end_month: date,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> list[dict]:
        ...


WINDOW_SYNC_OBSOLETE = "window_sync_obsolete"


class PostgresTransactionRepository:


    _write_wait_ms = REQUEST_WAIT_MS

    def __init__(self, conn, *, write_wait_ms: int | None = None):
        self.conn = conn
        if write_wait_ms is not None:
            self._write_wait_ms = write_wait_ms

    def begin_household_write(self, group_id: str) -> None:


        acquire_household_write_lock(self.conn.cursor(), [group_id], wait_ms=self._write_wait_ms)

    def _households_of(self, cursor, transaction_ids, *, also=()) -> list[str]:


        households = {group_id for group_id in also if group_id}
        ids = sorted({transaction_id for transaction_id in transaction_ids if transaction_id})
        if ids:
            cursor.execute(
                "SELECT DISTINCT group_id FROM transaction_details WHERE transaction_id = ANY(%s)",
                (ids,),
            )
            households |= {row[0] for row in cursor.fetchall()}
        return sorted(households)

    @classmethod
    def _refuse_a_flipped_sign(
        cls,
        cursor,
        *,
        transaction_id: str,
        amount: int,
        personal_user_id: str,
        shared_group_id: str | None,
        include_shared: bool,
    ) -> None:


        params: list = [transaction_id, amount]
        reach = cls._access_filters(
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            params=params,
            include_shared=include_shared,
        )
        cursor.execute(
            f"""
            SELECT 1 FROM transaction_details
            WHERE transaction_id = %s
              AND COALESCE(deleted, FALSE) = FALSE
              AND {NOT_AN_ADVANCE_SQL}
              AND NOT ({SAME_SIGN_SQL})
              AND {" AND ".join(reach) if reach else "FALSE"}
            """,
            params,
        )
        if cursor.fetchone() is not None:

            raise Refusal("amount_sign_changed")

    @staticmethod
    def _stamp_written(cursor, transaction_ids, households) -> None:


        stamp_rows_named(cursor, list(transaction_ids), group_ids=list(households))

    @staticmethod
    def _rows_their_originals_already_show(cursor, normalized_rows: list[tuple], rows: list[dict]) -> dict[str, str]:


        pairs = sorted({(row[0], source["group_id"]) for row, source in zip(normalized_rows, rows) if row[0]})
        if not pairs:
            return {}


        cursor.execute(
            "SELECT given_transaction_id, shown_transaction_id "
            "FROM public.details_already_showing_originals(%s::text[], %s::text[])",
            ([pair[0] for pair in pairs], [pair[1] for pair in pairs]),
        )
        return {given: shown for given, shown in cursor.fetchall()}


    LINE_ITEM_COLUMNS = (
        "transaction_id", "group_id", "owner_user_id", "line_number", "name", "amount",
        "category", "category_source", "ai_category", "ai_confidence",
        "ai_model", "ai_prompt_version", "confirmed_by", "confirmed_at", "memo",
    )

    def replace_line_items(
        self, *, transaction_id: str, group_id: str, owner_user_id: str, items: list[dict],
    ) -> int:


        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT line_number, confirmed_by, confirmed_at FROM transaction_line_items "
            "WHERE transaction_id = %s",
            (transaction_id,),
        )
        confirmed = {row[0]: (row[1], row[2]) for row in cursor.fetchall()}
        cursor.execute("DELETE FROM transaction_line_items WHERE transaction_id = %s",
                       (transaction_id,))
        written = 0
        for item in items:
            carried_by, carried_at = confirmed.get(item.get("line_number"), (None, None))
            values = {
                **{column: None for column in self.LINE_ITEM_COLUMNS},
                **item,
                "transaction_id": transaction_id,
                "group_id": group_id,
                "owner_user_id": owner_user_id,
                "confirmed_by": item.get("confirmed_by", carried_by),
                "confirmed_at": item.get("confirmed_at", carried_at),
            }
            cursor.execute(
                "INSERT INTO transaction_line_items (" + ", ".join(self.LINE_ITEM_COLUMNS) + ") "
                "VALUES (" + ", ".join(["%s"] * len(self.LINE_ITEM_COLUMNS)) + ")",
                tuple(values[column] for column in self.LINE_ITEM_COLUMNS),
            )
            written += 1
        return written

    def list_line_items(self, *, transaction_ids: list[str]) -> list[dict]:
        if not transaction_ids:
            return []
        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT " + ", ".join(self.LINE_ITEM_COLUMNS) + " FROM transaction_line_items "
            "WHERE transaction_id = ANY(%s) ORDER BY transaction_id, line_number",
            (list(transaction_ids),),
        )
        return [dict(zip(self.LINE_ITEM_COLUMNS, row)) for row in cursor.fetchall()]

    def confirm_line_items(self, *, transaction_id: str, confirmed_by: str) -> int:


        cursor = self.conn.cursor()
        cursor.execute(
            "UPDATE transaction_line_items "
            "SET confirmed_by = %s, confirmed_at = CURRENT_TIMESTAMP, "
            "    updated_at = CURRENT_TIMESTAMP "
            "WHERE transaction_id = %s",
            (confirmed_by, transaction_id),
        )
        return cursor.rowcount

    def list_confirmed_line_items(self, *, group_id: str) -> list[dict]:


        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT " + ", ".join(self.LINE_ITEM_COLUMNS) + " FROM transaction_line_items "
            "WHERE group_id = %s AND confirmed_at IS NOT NULL "
            "ORDER BY transaction_id, line_number",
            (group_id,),
        )
        return [dict(zip(self.LINE_ITEM_COLUMNS, row)) for row in cursor.fetchall()]

    def list_all(
        self,
        *,
        scope: str | None = None,
        month: date | None = None,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> list[Transaction]:
        cursor = self.conn.cursor()
        query = self._base_select_query()
        params: list = []
        filters = ["COALESCE(deleted, FALSE) = FALSE"]
        filters.extend(
            self._access_filters(
                personal_user_id=personal_user_id,
                shared_group_id=shared_group_id,
                params=params,
                include_shared=include_shared,
            )
        )
        if scope:
            filters.append("scope = %s")
            params.append(scope)
        if month:
            start_of_month = datetime.combine(month.replace(day=1), datetime.min.time())
            filters.append("usage_date >= %s")
            params.append(start_of_month)

            next_month = shift_month(month, 1)
            if next_month is not None:
                filters.append("usage_date < %s")
                params.append(datetime.combine(next_month, datetime.min.time()))
        query += " WHERE " + " AND ".join(filters)
        query += " ORDER BY usage_date DESC, id DESC"
        cursor.execute(query, params)
        return [self._to_transaction(row) for row in cursor.fetchall()]

    def list_all_between(
        self,
        *,
        start_month: date,
        end_month: date,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> list[Transaction]:
        cursor = self.conn.cursor()
        query = self._base_select_query()
        params: list = []
        filters = self._between_filters(
            start_month=start_month,
            end_month=end_month,
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            params=params,
            include_shared=include_shared,
        )
        query += " WHERE " + " AND ".join(filters)
        query += " ORDER BY usage_date DESC, id DESC"
        cursor.execute(query, params)
        return [self._to_transaction(row) for row in cursor.fetchall()]

    def list_monthly_cashflow_between(
        self,
        *,
        start_month: date,
        end_month: date,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> list[dict]:


        cursor = self.conn.cursor()
        params: list = []
        filters = self._between_filters(
            start_month=start_month,
            end_month=end_month,
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            params=params,
            include_shared=include_shared,
        )
        cursor.execute(
            f"""
            SELECT date_trunc('month', usage_date)::date AS month,
                   scope,
                   SUM(amount) AS amount,
                   COUNT(*) AS transaction_count
            FROM transaction_details
            WHERE {' AND '.join(filters)}
            GROUP BY 1, 2
            ORDER BY 1, 2
            """,
            params,
        )
        return [
            {"month": row[0], "scope": row[1], "amount": int(row[2]), "transaction_count": int(row[3])}
            for row in cursor.fetchall()
        ]

    def list_category_monthly_totals_between(
        self,
        *,
        start_month: date,
        end_month: date,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> list[dict]:


        has_items = (
            "EXISTS (SELECT 1 FROM transaction_line_items li "
            "WHERE li.transaction_id = transaction_details.transaction_id)"
        )
        totals: dict[tuple, dict] = {}
        for row in self._plain_category_totals(
            start_month=start_month, end_month=end_month,
            personal_user_id=personal_user_id, shared_group_id=shared_group_id,
            include_shared=include_shared, item_predicate=f"NOT {has_items}",
        ):
            totals[(row["month"], row["scope"], row["category"])] = row

        for month, scope, transaction_id, amount in self._transactions_with_line_items(
            start_month=start_month, end_month=end_month,
            personal_user_id=personal_user_id, shared_group_id=shared_group_id,
            include_shared=include_shared, item_predicate=has_items,
        ):
            items = self.list_line_items(transaction_ids=[transaction_id])
            for category, share in split_amount_by_line_items(amount=amount, items=items).items():
                key = (month, scope, category)
                entry = totals.setdefault(
                    key, {"month": month, "scope": scope, "category": category,
                          "amount": 0, "transaction_count": 0})
                entry["amount"] += share
                entry["transaction_count"] += 1

        return [totals[key] for key in sorted(
            totals, key=lambda key: (key[0], key[1] or "", key[2] or ""))]

    def _plain_category_totals(
        self, *, start_month: date, end_month: date, personal_user_id: str | None,
        shared_group_id: str | None, include_shared: bool, item_predicate: str,
    ) -> list[dict]:
        cursor = self.conn.cursor()
        params: list = []
        filters = self._between_filters(
            start_month=start_month,
            end_month=end_month,
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            params=params,
            include_shared=include_shared,
        )
        cursor.execute(
            f"""
            SELECT date_trunc('month', usage_date)::date AS month,
                   scope,
                   category,
                   SUM(amount) AS amount,
                   COUNT(*) AS transaction_count
            FROM transaction_details
            WHERE {' AND '.join(filters)} AND {item_predicate}
            GROUP BY 1, 2, 3
            ORDER BY 1, 2, 3
            """,
            params,
        )
        return [
            {
                "month": row[0],
                "scope": row[1],
                "category": row[2],
                "amount": int(row[3]),
                "transaction_count": int(row[4]),
            }
            for row in cursor.fetchall()
        ]

    def _transactions_with_line_items(
        self, *, start_month: date, end_month: date, personal_user_id: str | None,
        shared_group_id: str | None, include_shared: bool, item_predicate: str,
    ) -> list[tuple]:
        cursor = self.conn.cursor()
        params: list = []
        filters = self._between_filters(
            start_month=start_month,
            end_month=end_month,
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            params=params,
            include_shared=include_shared,
        )
        cursor.execute(
            f"""
            SELECT date_trunc('month', usage_date)::date AS month,
                   scope,
                   transaction_id,
                   amount
            FROM transaction_details
            WHERE {' AND '.join(filters)} AND {item_predicate}
            ORDER BY 1, 2, 3
            """,
            params,
        )
        return [(row[0], row[1], row[2], int(row[3])) for row in cursor.fetchall()]

    def _between_filters(
        self,
        *,
        start_month: date,
        end_month: date,
        personal_user_id: str | None,
        shared_group_id: str | None,
        params: list,
        include_shared: bool,
    ) -> list[str]:
        start_of_range = datetime.combine(start_month.replace(day=1), datetime.min.time())
        next_month = shift_month(end_month, 1)
        filters = ["COALESCE(deleted, FALSE) = FALSE"]
        filters.extend(
            self._access_filters(
                personal_user_id=personal_user_id,
                shared_group_id=shared_group_id,
                params=params,
                include_shared=include_shared,
            )
        )
        filters.append("usage_date >= %s")
        params.append(start_of_range)

        if next_month is not None:
            filters.append("usage_date < %s")
            params.append(datetime.combine(next_month, datetime.min.time()))
        return filters

    def list_for_payment_window(
        self,
        *,
        source_labels: list[str],
        start_date: date,
        end_date_exclusive: date,
        personal_user_ids: list[str],
        shared_group_id: str,
        include_shared: bool,
    ) -> list[Transaction]:


        if not source_labels or not personal_user_ids:
            return []
        cursor = self.conn.cursor()


        query = self._base_select_query() + f"""
            WHERE deleted = FALSE
              AND scope IN ('personal', 'shared')
              AND {access_predicate(user="%s", group="%s", include_shared=include_shared, many_users=True)}
              AND source = ANY(%s)
              AND usage_date >= %s
              AND usage_date < %s
            ORDER BY usage_date DESC, id DESC
        """
        cursor.execute(
            query,
            (shared_group_id, list(personal_user_ids), source_labels, start_date, end_date_exclusive),
        )
        return [self._to_transaction(row) for row in cursor.fetchall()]

    def get(
        self,
        row_id: int,
        *,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> Transaction | None:
        cursor = self.conn.cursor()
        params: list = [row_id]
        query = self._base_select_query() + " WHERE id = %s"
        access_filters = self._access_filters(
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            params=params,
            include_shared=include_shared,
        )
        if access_filters:
            query += " AND " + " AND ".join(access_filters)
        cursor.execute(query, params)
        row = cursor.fetchone()
        return self._to_transaction(row) if row else None

    def get_by_transaction_id(
        self,
        transaction_id: str,
        *,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> Transaction | None:
        cursor = self.conn.cursor()
        params: list = [transaction_id]
        query = self._base_select_query() + " WHERE transaction_id = %s"
        access_filters = self._access_filters(
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            params=params,
            include_shared=include_shared,
        )
        if access_filters:
            query += " AND " + " AND ".join(access_filters)
        cursor.execute(query, params)
        row = cursor.fetchone()
        return self._to_transaction(row) if row else None

    def list_by_merchant_normalized(
        self,
        merchant_normalizeds: list[str],
        *,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> list[Transaction]:
        if not merchant_normalizeds:
            return []
        cursor = self.conn.cursor()
        params: list = [merchant_normalizeds]
        query = self._base_select_query() + """
            WHERE COALESCE(deleted, FALSE) = FALSE
              AND merchant_normalized = ANY(%s)
        """
        access_filters = self._access_filters(
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            params=params,
            include_shared=include_shared,
        )
        if access_filters:
            query += " AND " + " AND ".join(access_filters)
        query += " ORDER BY usage_date DESC, id DESC"
        cursor.execute(query, params)
        return [self._to_transaction(row) for row in cursor.fetchall()]

    def list_active_message_ids(self) -> set[str]:
        cursor = self.conn.cursor()
        cursor.execute(
            """
            SELECT message_id
            FROM transaction_details
            WHERE COALESCE(deleted, FALSE) = FALSE
              AND message_id IS NOT NULL
            ORDER BY message_id
            """
        )
        return {row[0] for row in cursor.fetchall()}

    def list_window_rows(
        self,
        *,
        sources: list[str],
        start_date: date,
        end_date_exclusive: date,
    ) -> list[dict]:


        if not sources:
            return []
        cursor = self.conn.cursor()
        cursor.execute(
            """
            SELECT transaction_id, source, usage_date, amount, merchant, personal_user_id
            FROM transaction_details
            WHERE source = ANY(%s)
              AND usage_date >= %s
              AND usage_date < %s
              -- A logically deleted row is not in the window. Counting it would hand the
              -- plan a row to remove again on every run (#374).
              AND COALESCE(deleted, FALSE) = FALSE
            ORDER BY usage_date, transaction_id
            """,
            (sources, start_date, end_date_exclusive),
        )
        return [
            {
                "transaction_id": row[0],
                "source": row[1],
                "usage_date": row[2],
                "amount": row[3],
                "merchant": row[4],
                "personal_user_id": row[5],
            }
            for row in cursor.fetchall()
        ]

    def set_settlement_override(
        self,
        transaction_id: str,
        override: str | None,
        *,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> int:


        if not personal_user_id or not shared_group_id:

            return 0
        cursor = self.conn.cursor()
        acquire_household_write_lock(cursor, [shared_group_id], wait_ms=self._write_wait_ms)
        params: list = [override, transaction_id]


        query = (
            "UPDATE transaction_details SET settlement_override = %s "
            "WHERE transaction_id = %s AND COALESCE(deleted, FALSE) = FALSE "
            f"AND {NOT_AN_ADVANCE_SQL}"
        )
        access_filters = self._access_filters(
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            params=params,
            include_shared=include_shared,
        )
        if access_filters:
            query += " AND " + " AND ".join(access_filters)
        cursor.execute(query, params)
        updated = cursor.rowcount
        self.conn.commit()
        return updated

    def update_manual_transaction(
        self,
        transaction_id: str,
        *,
        usage_date,
        amount: int,
        merchant: str,
        category: str | None,
        scope: str | None,
        source: str,
        personal_user_id: str,
        shared_group_id: str | None,
        include_shared: bool,
    ) -> bool:


        if not personal_user_id or not shared_group_id:
            return False
        cursor = self.conn.cursor()
        acquire_household_write_lock(cursor, [shared_group_id], wait_ms=self._write_wait_ms)
        before = lock_ownership(cursor, transaction_ids=[transaction_id]) if scope is not None else []
        params: list = [
            usage_date, amount, merchant, merchant.upper(), category, scope,
            source, amount, transaction_id,
        ]
        query = """
            UPDATE transaction_details
            SET usage_date = %s,
                amount = %s,
                merchant = %s,
                merchant_normalized = %s,
                category = %s,
                scope = COALESCE(%s, scope),
                source = %s
            WHERE {same_sign}
              AND transaction_id = %s
              AND transaction_id LIKE 'manual-%%'
              AND COALESCE(deleted, FALSE) = FALSE
              AND {not_an_advance}
        """.format(not_an_advance=NOT_AN_ADVANCE_SQL, same_sign=SAME_SIGN_SQL)
        access_filters = self._access_filters(
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            params=params,
            include_shared=include_shared,
        )
        if access_filters:
            query += " AND " + " AND ".join(access_filters)
        cursor.execute(query, params)
        updated = cursor.rowcount
        if not updated:
            try:
                self._refuse_a_flipped_sign(
                    cursor, transaction_id=transaction_id, amount=amount,
                    personal_user_id=personal_user_id, shared_group_id=shared_group_id,
                    include_shared=include_shared,
                )
            except Refusal:
                self.conn.rollback()
                raise
        if updated:

            self._stamp_written(cursor, [transaction_id], [shared_group_id])
            try:
                record_ownership_moves(cursor, before, group_id=shared_group_id, actor_user_id=personal_user_id)
            except Exception:
                self.conn.rollback()
                raise
        self.conn.commit()
        return updated > 0

    def delete_manual_transaction(
        self,
        transaction_id: str,
        *,
        personal_user_id: str,
        shared_group_id: str | None,
        include_shared: bool,
    ):


        if not personal_user_id or not shared_group_id:
            return None
        cursor = self.conn.cursor()
        acquire_household_write_lock(cursor, [shared_group_id], wait_ms=self._write_wait_ms)
        params: list = [transaction_id]


        query = """
            UPDATE transaction_details
            SET deleted = TRUE,
                deleted_at = timezone('UTC', now()),
                deletion_reason = 'manual_transaction_deleted'
            WHERE transaction_id = %s
              AND transaction_id LIKE 'manual-%%'
              AND COALESCE(deleted, FALSE) = FALSE
              AND {not_an_advance}
        """.format(not_an_advance=NOT_AN_ADVANCE_SQL)
        access_filters = self._access_filters(
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            params=params,
            include_shared=include_shared,
        )
        if access_filters:
            query += " AND " + " AND ".join(access_filters)
        cursor.execute(query + " RETURNING deleted_at", params)
        row = cursor.fetchone()
        self.conn.commit()
        return row[0] if row else None


    def create_advance_bundle(
        self,
        *,
        advance_group_id: str,
        group_id: str,
        payer_user_id: str,
        total_amount: int,
        member_count: int,
        registered_by: str,
        rows: list[dict],
        personal_user_id: str,
        include_shared: bool,
        source_transaction_id: str | None = None,
        source_amount: int | None = None,
    ) -> None:


        normalized_rows = [self._projection_row_tuple(row) for row in rows]
        if not normalized_rows:
            raise AdvanceRefusedError("an advance with no rows is not an advance")


        payer_rows = [row for row in rows if row.get("personal_user_id") == payer_user_id]
        amounts = [int(row["amount"]) for row in rows]
        if (
            len(payer_rows) != 1
            or int(payer_rows[0]["amount"]) >= 0
            or 0 in amounts
            or sum(amounts) != 0
        ):
            raise AdvanceRefusedError(
                f"{advance_group_id}: an advance is one row of the payer's holding minus the others' "
                f"non-zero shares, summing to 0; got {sorted(amounts)}"
            )
        if source_transaction_id is not None and source_amount is None:
            raise AdvanceRefusedError("a conversion states the amount it divided")
        cursor = self.conn.cursor()
        try:
            acquire_household_write_lock(cursor, [group_id], wait_ms=self._write_wait_ms)
            if source_transaction_id is not None:


                source_params: list = [source_transaction_id, int(source_amount)]
                query = """
                    UPDATE transaction_details
                    SET deleted = TRUE,
                        deleted_at = timezone('UTC', now()),
                        deletion_reason = 'converted_to_advance'
                    WHERE transaction_id = %s
                      AND amount = %s
                      AND transaction_id LIKE 'manual-%%'
                      AND {not_an_advance}
                      AND COALESCE(deleted, FALSE) = FALSE
                """.format(not_an_advance=NOT_AN_ADVANCE_SQL)
                reach = self._access_filters(
                    personal_user_id=personal_user_id,
                    shared_group_id=group_id,
                    params=source_params,
                    include_shared=include_shared,
                )
                query += " AND " + (" AND ".join(reach) if reach else "FALSE")
                cursor.execute(query, source_params)
                if cursor.rowcount != 1:
                    raise AdvanceRefusedError(
                        f"{source_transaction_id}: not a manual row this member can convert"
                    )
            cursor.execute(
                """
                INSERT INTO advance_groups (
                    advance_group_id, group_id, payer_user_id, total_amount,
                    member_count, row_count, source_transaction_id, registered_by
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    advance_group_id, group_id, payer_user_id, total_amount,
                    member_count, len(normalized_rows), source_transaction_id, registered_by,
                ),
            )
            self._upsert_projection_rows(cursor, normalized_rows)
            self._stamp_written(cursor, [row[0] for row in normalized_rows], [group_id])
        except Exception:
            self.conn.rollback()
            raise
        self.conn.commit()

    def load_advance_bundle(self, advance_group_id: str, *, group_id: str) -> dict | None:
        cursor = self.conn.cursor()
        cursor.execute(
            f"""
            SELECT advance_group_id, group_id, payer_user_id, total_amount,
                   member_count, row_count, source_transaction_id, registered_by, registered_at
            FROM advance_groups
            WHERE advance_group_id = %s AND {household_row_predicate(group="%s")}
            """,
            (advance_group_id, group_id),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        return dict(
            zip(
                (
                    "advance_group_id", "group_id", "payer_user_id", "total_amount",
                    "member_count", "row_count", "source_transaction_id",
                    "registered_by", "registered_at",
                ),
                row,
            )
        )

    def registered_by_for_advance_groups(self, advance_group_ids, *, group_id: str) -> dict[str, str]:


        ids = sorted({advance_group_id for advance_group_id in advance_group_ids if advance_group_id})
        if not ids:
            return {}
        cursor = self.conn.cursor()
        cursor.execute(
            f"""
            SELECT advance_group_id, registered_by
            FROM advance_groups
            WHERE advance_group_id = ANY(%s) AND {household_row_predicate(group="%s")}
            """,
            (ids, group_id),
        )
        return {row[0]: row[1] for row in cursor.fetchall()}

    def advance_breakdowns_for_viewer(
        self, advance_group_ids, *, group_id: str, viewer_user_id: str
    ) -> dict[str, dict]:


        ids = sorted({advance_group_id for advance_group_id in advance_group_ids if advance_group_id})
        if not ids:
            return {}
        cursor = self.conn.cursor()
        cursor.execute(
            """
            SELECT g.advance_group_id, g.total_amount, d.personal_user_id, d.amount
            FROM advance_groups AS g
            JOIN transaction_details AS d
              ON d.advance_group_id = g.advance_group_id AND d.group_id = g.group_id
            JOIN users AS u
              ON u.user_id = d.personal_user_id AND u.active
            WHERE g.advance_group_id = ANY(%s)
              AND g.group_id = %s
              AND COALESCE(d.deleted, FALSE) = FALSE
              AND EXISTS (
                    SELECT 1
                    FROM transaction_details AS mine
                    WHERE mine.advance_group_id = g.advance_group_id
                      AND mine.group_id = g.group_id
                      AND mine.personal_user_id = %s
                      AND COALESCE(mine.deleted, FALSE) = FALSE)
            ORDER BY g.advance_group_id, d.amount, d.personal_user_id
            """,
            (ids, group_id, viewer_user_id),
        )
        breakdowns: dict[str, dict] = {}
        for advance_group_id, total_amount, user_id, amount in cursor.fetchall():
            bundle = breakdowns.setdefault(advance_group_id, {"total": total_amount, "members": []})
            bundle["members"].append({"user_id": user_id, "amount": amount})
        return breakdowns

    def describe_advance_bundle(self, advance_group_id: str, *, group_id: str) -> dict | None:


        cursor = self.conn.cursor()
        cursor.execute(
            f"""
            SELECT source, usage_date
            FROM transaction_details
            WHERE advance_group_id = %s
              AND COALESCE(deleted, FALSE) = FALSE
              AND {household_row_predicate(group="%s")}
            ORDER BY transaction_id
            LIMIT 1
            """,
            (advance_group_id, group_id),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        return {"source": row[0], "usage_date": row[1]}

    def _lock_advance_rows(self, cursor, advance_group_id: str, *, group_id: str) -> tuple[int, int]:


        cursor.execute(
            f"""
            SELECT COUNT(*), COALESCE(SUM(amount), 0)
            FROM (
                SELECT amount
                FROM transaction_details
                WHERE advance_group_id = %s
                  AND {IS_AN_ADVANCE_SQL}
                  AND COALESCE(deleted, FALSE) = FALSE
                  AND {household_row_predicate(group="%s")}
                ORDER BY transaction_id
                FOR UPDATE
            ) AS bundle
            """,
            (advance_group_id, group_id),
        )
        count, total = cursor.fetchone()
        return int(count), int(total)

    def _retire_advance_rows(self, cursor, advance_group_id: str, *, group_id: str, reason: str) -> int:
        cursor.execute(
            f"""
            UPDATE transaction_details
            SET deleted = TRUE,
                deleted_at = timezone('UTC', now()),
                deletion_reason = %s
            WHERE advance_group_id = %s
              AND COALESCE(deleted, FALSE) = FALSE
              AND {household_row_predicate(group="%s")}
            """,
            (reason, advance_group_id, group_id),
        )
        return cursor.rowcount

    def revert_advance_bundle(
        self,
        *,
        advance_group_id: str,
        group_id: str,
        header: dict,
        new_transaction_id: str,
    ) -> None:


        cursor = self.conn.cursor()
        try:
            acquire_household_write_lock(cursor, [group_id], wait_ms=self._write_wait_ms)
            count, total = self._lock_advance_rows(cursor, advance_group_id, group_id=group_id)


            if count != int(header["row_count"]) or total not in (0, int(header["total_amount"])):
                raise AdvanceRefusedError(
                    f"{advance_group_id}: the bundle holds {count} row(s) worth {total}, "
                    f"declared {header['row_count']} worth 0 (or {header['total_amount']} before the migration)"
                )
            retired = self._retire_advance_rows(
                cursor, advance_group_id, group_id=group_id, reason="advance_reverted"
            )
            if retired != count:
                raise AdvanceRefusedError(f"{advance_group_id}: retired {retired} of {count} row(s)")
            source_transaction_id = header.get("source_transaction_id")
            if source_transaction_id is not None:


                cursor.execute(
                    f"""
                    UPDATE transaction_details
                    SET deleted = FALSE, deleted_at = NULL, deletion_reason = NULL
                    WHERE transaction_id = %s
                      AND deletion_reason = 'converted_to_advance'
                      AND COALESCE(deleted, FALSE) = TRUE
                      AND {household_row_predicate(group="%s")}
                    """,
                    (source_transaction_id, group_id),
                )
                if cursor.rowcount != 1:
                    raise AdvanceRefusedError(f"{source_transaction_id}: the row this advance replaced is not restorable")
            else:


                self._upsert_projection_rows(
                    cursor,
                    [self._projection_row_tuple(self._row_to_restore(cursor, advance_group_id, header, new_transaction_id))],
                )
                self._stamp_written(cursor, [new_transaction_id], [group_id])
            cursor.execute(
                f"DELETE FROM advance_groups WHERE advance_group_id = %s AND {household_row_predicate(group='%s')}",
                (advance_group_id, group_id),
            )
        except Exception:
            self.conn.rollback()
            raise
        self.conn.commit()

    def _row_to_restore(self, cursor, advance_group_id: str, header: dict, new_transaction_id: str) -> dict:


        cursor.execute(
            """
            SELECT source, source_record_id, usage_date, merchant, merchant_normalized,
                   category, category_source, category_score, needs_review
            FROM transaction_details
            WHERE advance_group_id = %s
            ORDER BY transaction_id
            LIMIT 1
            """,
            (advance_group_id,),
        )
        row = cursor.fetchone()
        if row is None:
            raise AdvanceRefusedError(f"{advance_group_id}: nothing to describe the restored row with")
        (source, source_record_id, usage_date, merchant, merchant_normalized,
         category, category_source, category_score, needs_review) = row
        return {
            "transaction_id": new_transaction_id,
            "message_id": new_transaction_id,
            "source": source,
            "source_record_id": source_record_id or new_transaction_id,
            "occurred_at": usage_date,
            "amount": int(header["total_amount"]),
            "merchant_name": merchant,
            "merchant_normalized": merchant_normalized or merchant,
            "category": category,
            "category_source": category_source,
            "category_score": category_score,
            "needs_review": bool(needs_review),
            "scope": "shared",
            "personal_user_id": header["registered_by"],
            "group_id": header["group_id"],
            "deleted": False,
        }

    def cancel_advance_bundle(self, *, advance_group_id: str, group_id: str, header: dict) -> None:
        cursor = self.conn.cursor()
        try:
            acquire_household_write_lock(cursor, [group_id], wait_ms=self._write_wait_ms)
            count, _ = self._lock_advance_rows(cursor, advance_group_id, group_id=group_id)
            if count != int(header["row_count"]):
                raise AdvanceRefusedError(
                    f"{advance_group_id}: the bundle holds {count} row(s), declared {header['row_count']}"
                )
            retired = self._retire_advance_rows(
                cursor, advance_group_id, group_id=group_id, reason="advance_cancelled"
            )
            if retired != count:
                raise AdvanceRefusedError(f"{advance_group_id}: retired {retired} of {count} row(s)")
            cursor.execute(
                f"DELETE FROM advance_groups WHERE advance_group_id = %s AND {household_row_predicate(group='%s')}",
                (advance_group_id, group_id),
            )
        except Exception:
            self.conn.rollback()
            raise
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def sync_projection_rows(self, rows: list[dict], *, paid_months: PaidMonthRule) -> int:


        cursor = self.conn.cursor()
        normalized_rows = [self._projection_row_tuple(row) for row in rows]
        try:
            if normalized_rows:


                households = self._households_of(
                    cursor, [row[0] for row in normalized_rows], also={row["group_id"] for row in rows})
                acquire_household_write_lock(cursor, households, wait_ms=self._write_wait_ms)


                shown = self._rows_their_originals_already_show(cursor, normalized_rows, rows)
                if shown:
                    normalized_rows = [(shown.get(row[0], row[0]),) + row[1:] for row in normalized_rows]
                    targets = [row[0] for row in normalized_rows]
                    if len(set(targets)) != len(targets) or any(not target for target in targets):
                        raise OriginStampError("two rows of one projection resolve to the same row")
                normalized_rows = self._freeze_paid_months(cursor, normalized_rows, households, paid_months)
            self._upsert_projection_rows(cursor, normalized_rows)
            if normalized_rows:
                self._stamp_written(cursor, [row[0] for row in normalized_rows], households)
        except Exception:
            self.conn.rollback()
            raise
        self.conn.commit()
        return len(normalized_rows)


    _PAID_MONTH_COLUMNS = (
        (2, "source"),
        (4, "usage_date"),
        (5, "amount"),
        (13, "scope"),
        (14, "personal_user_id"),
        (21, "settlement_status"),
    )

    @classmethod
    def _freeze_paid_months(cls, cursor, normalized_rows: list[tuple], households, paid_months: PaidMonthRule) -> list[tuple]:


        paid = paid_payment_ids(cursor, households)
        if not paid or not normalized_rows:
            return normalized_rows
        columns = [name for _, name in cls._PAID_MONTH_COLUMNS]
        cursor.execute(
            f"""
            SELECT transaction_id, group_id, is_edited, {", ".join(columns)}
            FROM transaction_details
            WHERE transaction_id = ANY(%s)
            """,
            (sorted({row[0] for row in normalized_rows}),),
        )
        stored = {
            found[0]: {"group_id": found[1], "is_edited": bool(found[2]), **dict(zip(columns, found[3:]))}
            for found in cursor.fetchall()
        }
        index = paid_months.card_index
        written: list[tuple] = []
        left_out: list[str] = []
        for row in normalized_rows:
            before = stored.get(row[0])
            if before is None:
                month = payment_id_of(index, row[2], row[4])
                if month is not None and (row[15], month) in paid:
                    left_out.append(month)
                    continue
                written.append(row)
                continue
            group = before["group_id"] or row[15]
            months = (
                payment_id_of(index, before["source"], before["usage_date"]),
                payment_id_of(index, row[2], before["usage_date"] if before["is_edited"] else row[4]),
            )
            if any(month is not None and (group, month) in paid for month in months):
                kept = list(row)
                for position, name in cls._PAID_MONTH_COLUMNS:
                    kept[position] = before[name]
                row = tuple(kept)
            written.append(row)
        if left_out:
            if paid_months.new_rows == REFUSE_NEW_ROWS:
                refuse_paid_months(left_out)
            warn_skipped(left_out, len(left_out))
        return written

    _EDIT_STATE_COLUMNS = (


        "deleted",
        "is_edited",
        "scope",
        "category",
        "category_source",
        "source",
        "usage_date",
        "amount",
        "merchant",
    )

    def load_edit_state(self, transaction_ids) -> dict[str, dict | None]:
        return self._select_edit_state(self.conn.cursor(), transaction_ids, lock=False)

    def _select_edit_state(self, cursor, transaction_ids, *, lock: bool) -> dict[str, dict | None]:
        ids = sorted(set(transaction_ids))
        if not ids:
            return {}
        cursor.execute(
            f"""
            SELECT transaction_id, {", ".join(self._EDIT_STATE_COLUMNS)}
            FROM transaction_details
            WHERE transaction_id = ANY(%s)
            ORDER BY transaction_id
            {"FOR UPDATE" if lock else ""}
            """,
            (ids,),
        )
        found = {row[0]: dict(zip(self._EDIT_STATE_COLUMNS, row[1:])) for row in cursor.fetchall()}
        return {transaction_id: found.get(transaction_id) for transaction_id in ids}

    def sync_window_rows(
        self,
        rows: list[dict],
        obsolete_transaction_ids,
        *,
        paid_months: PaidMonthRule,
        carries=(),
        expected_state: dict[str, dict | None] | None = None,
    ) -> tuple[int, int]:


        cursor = self.conn.cursor()
        normalized_rows = [self._projection_row_tuple(row) for row in rows]
        obsolete = sorted(set(obsolete_transaction_ids))
        expected = expected_state or {}
        try:

            households = self._households_of(
                cursor,
                [row[0] for row in normalized_rows] + obsolete + list(expected)
                + [end for pair in carries for end in pair],
                also={row["group_id"] for row in rows},
            )
            if households:
                acquire_household_write_lock(cursor, households, wait_ms=self._write_wait_ms)

                self._refuse_paid_window(cursor, normalized_rows, obsolete, carries, households, paid_months)
            state = self._select_edit_state(cursor, expected, lock=True)
            changed = sorted(
                transaction_id for transaction_id in expected if state.get(transaction_id) != expected[transaction_id]
            )
            if changed:
                raise WindowChangedError(f"rows changed since the plan was made: {', '.join(changed)}")
            sortings = [
                (transaction_id, state[transaction_id])
                for transaction_id in sorted({row["transaction_id"] for row in rows})
                if state.get(transaction_id) and state[transaction_id]["is_edited"]
            ]
            sortings += [(target, state[source]) for source, target in carries]
            if self._rows_their_originals_already_show(cursor, normalized_rows, rows):


                raise WindowChangedError("an original of this window is already shown by a row with another id")
            self._upsert_projection_rows(cursor, normalized_rows)


            self._stamp_written(cursor, [row[0] for row in normalized_rows], households)
            self._apply_sortings(cursor, sortings)
            deleted = 0
            if obsolete:


                cursor.execute(
                    """
                    UPDATE transaction_details
                    SET deleted = TRUE,
                        deleted_at = timezone('UTC', now()),
                        deletion_reason = %s
                    WHERE transaction_id = ANY(%s)
                      AND COALESCE(deleted, FALSE) = FALSE
                    """,
                    (WINDOW_SYNC_OBSOLETE, obsolete),
                )
                deleted = cursor.rowcount
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        return len(normalized_rows), deleted

    def refuse_paid_window(self, rows: list[dict], obsolete_transaction_ids, *, carries=(), paid_months: PaidMonthRule) -> None:


        cursor = self.conn.cursor()
        normalized_rows = [self._projection_row_tuple(row) for row in rows]
        obsolete = sorted(set(obsolete_transaction_ids))
        households = self._households_of(
            cursor,
            [row[0] for row in normalized_rows] + obsolete + [end for pair in carries for end in pair],
            also={row["group_id"] for row in rows},
        )
        self._refuse_paid_window(cursor, normalized_rows, obsolete, carries, households, paid_months)

    @staticmethod
    def _refuse_paid_window(cursor, normalized_rows: list[tuple], obsolete, carries, households, paid_months: PaidMonthRule) -> None:


        paid = paid_payment_ids(cursor, households)
        if not paid:
            return
        incoming = {row[0]: row for row in normalized_rows}
        named = sorted(set(incoming) | set(obsolete) | {end for pair in carries for end in pair})
        cursor.execute(
            """
            SELECT transaction_id, group_id, is_edited, source, usage_date
            FROM transaction_details
            WHERE transaction_id = ANY(%s)
            """,
            (named,),
        )
        stored = {found[0]: found[1:] for found in cursor.fetchall()}
        index = paid_months.card_index
        touched: set[str] = set()
        for transaction_id in named:
            row = incoming.get(transaction_id)
            before = stored.get(transaction_id)
            group = (before[0] if before else None) or (row[15] if row else None)
            months = []
            if before is not None:
                months.append(payment_id_of(index, before[2], before[3]))
            if row is not None:
                months.append(payment_id_of(index, row[2], before[3] if before is not None and before[1] else row[4]))
            touched |= {month for month in months if month is not None and (group, month) in paid}
        if touched:
            refuse_paid_months(touched)

    @staticmethod
    def _apply_sortings(cursor, sortings: list[tuple[str, dict]]) -> None:
        if not sortings:
            return
        execute_values(
            cursor,
            """
            UPDATE transaction_details AS target
            SET scope = sorting.scope,
                category = sorting.category,
                category_source = sorting.category_source,
                is_edited = TRUE
            FROM (VALUES %s) AS sorting(transaction_id, scope, category, category_source)
            WHERE target.transaction_id = sorting.transaction_id
              -- A sorting is not handed to a logically deleted row: the purchase would leave
              -- the ledger with its sorting on a row nobody sees (#374).
              AND COALESCE(target.deleted, FALSE) = FALSE
            """,
            [
                (transaction_id, state["scope"], state["category"], state["category_source"])
                for transaction_id, state in sortings
            ],
            template="(%s, %s::text, %s::text, %s::text)",
            page_size=len(sortings),
        )
        if cursor.rowcount != len(sortings):
            raise LookupError(f"a sorting did not reach its row: {cursor.rowcount} of {len(sortings)} applied")

    def _upsert_projection_rows(self, cursor, normalized_rows: list[tuple]) -> None:
        if not normalized_rows:
            return
        execute_values(
            cursor,
            """
                INSERT INTO transaction_details (
                    transaction_id,
                    message_id,
                    source,
                    source_record_id,
                    usage_date,
                    amount,
                    merchant,
                    is_edited,
                    merchant_normalized,
                    category,
                    category_source,
                    category_score,
                    needs_review,
                    scope,
                    personal_user_id,
                    group_id,
                    category_feedback_status,
                    category_feedback_updated_at,
                    deleted,
                    deleted_at,
                    deletion_reason,
                    settlement_status,
                    settlement_override,
                    advance_group_id,
                    advance_payer_user_id
                )
                VALUES %s
                ON CONFLICT (transaction_id) WHERE transaction_id IS NOT NULL
                DO UPDATE SET
                    -- What a person set on the dashboard is the person's, not the
                    -- batch's. Every edit path marks the row is_edited, and a
                    -- projection re-run on a notice still waiting for its label
                    -- used to put the parser's values back every two hours (#198).
                    message_id = excluded.message_id,
                    -- An edit writes the card into source, but source is also the
                    -- row's ingestion identity, which the window sync matches
                    -- statement rows on once this puts it back (#133).
                    source = excluded.source,
                    source_record_id = excluded.source_record_id,
                    usage_date = CASE WHEN transaction_details.is_edited
                        THEN transaction_details.usage_date ELSE excluded.usage_date END,
                    amount = CASE WHEN transaction_details.is_edited
                        THEN transaction_details.amount ELSE excluded.amount END,
                    -- The merchant is the person's when they edited the row or the merchant itself
                    -- ('person'), unexplained when it differs from its original for a reason nobody
                    -- recorded, the statement's once a statement line was adopted, and undecided
                    -- while a row inside the card wall has no mark yet. Only a row that still shows
                    -- its original's merchant ('none'), and a row outside the wall, follows the
                    -- projection (#374). merchant_override itself is never assigned here.
                    merchant = CASE WHEN transaction_details.is_edited
                            OR COALESCE(transaction_details.merchant_override, '') IN ('person', 'unexplained')
                            OR transaction_details.adopted_statement_line_id IS NOT NULL
                            OR (transaction_details.merchant_override IS NULL
                                AND transaction_details.origin_card_type_id IS NOT NULL)
                        THEN transaction_details.merchant ELSE excluded.merchant END,
                    is_edited = COALESCE(transaction_details.is_edited, FALSE) OR excluded.is_edited,
                    merchant_normalized = CASE WHEN transaction_details.is_edited
                            OR COALESCE(transaction_details.merchant_override, '') IN ('person', 'unexplained')
                            OR transaction_details.adopted_statement_line_id IS NOT NULL
                            OR (transaction_details.merchant_override IS NULL
                                AND transaction_details.origin_card_type_id IS NOT NULL)
                        THEN transaction_details.merchant_normalized ELSE excluded.merchant_normalized END,
                    category = CASE WHEN transaction_details.is_edited
                        THEN transaction_details.category ELSE excluded.category END,
                    category_source = CASE WHEN transaction_details.is_edited
                        THEN transaction_details.category_source ELSE excluded.category_source END,
                    category_score = excluded.category_score,
                    needs_review = excluded.needs_review,
                    scope = CASE WHEN transaction_details.is_edited
                        THEN transaction_details.scope ELSE excluded.scope END,
                    personal_user_id = CASE WHEN transaction_details.is_edited
                        THEN transaction_details.personal_user_id
                        ELSE COALESCE(excluded.personal_user_id, transaction_details.personal_user_id) END,
                    -- The group a row was registered in is its group for good.
                    group_id = COALESCE(transaction_details.group_id, excluded.group_id),
                    category_feedback_status = CASE WHEN transaction_details.is_edited
                        THEN transaction_details.category_feedback_status ELSE excluded.category_feedback_status END,
                    category_feedback_updated_at = CASE WHEN transaction_details.is_edited
                        THEN transaction_details.category_feedback_updated_at
                        ELSE excluded.category_feedback_updated_at END,
                    -- deleted / deleted_at / deletion_reason are not assigned: a logical delete
                    -- is a decision about the row, and a projection re-run must not undo it
                    -- (#374). Every reachable projection passes no overrides, so assigning
                    -- them here put `false` back on each run. A new row takes what it is given.
                    -- A projection that does not carry these must not blank them.
                    -- A partial sync, such as a manual row being edited, supplies
                    -- neither; and the override is the row's own, never the
                    -- projection's, so it is only ever kept.
                    settlement_status = COALESCE(excluded.settlement_status, transaction_details.settlement_status),
                    settlement_override = transaction_details.settlement_override,
                    -- #331. A projection knows nothing about advances, so a
                    -- resync must not be able to blank them. Same shape as
                    -- group_id above: what the row has always wins.
                    advance_group_id =
                        COALESCE(transaction_details.advance_group_id, excluded.advance_group_id),
                    advance_payer_user_id =
                        COALESCE(transaction_details.advance_payer_user_id, excluded.advance_payer_user_id)
            """,
            normalized_rows,
        )

    def assign_transaction_ownership(
        self,
        *,
        transaction_id: str,
        personal_user_id: str,
        shared_group_id: str | None,
        scope: str | None,
        group_id: str,
    ) -> None:


        if not personal_user_id or not group_id:
            raise RowWithoutOwnerError(f"{transaction_id}: ownership needs both a user and a group")
        cursor = self.conn.cursor()
        resolved_scope = scope or "personal"
        cursor.execute(
            """
            UPDATE transaction_details
            SET personal_user_id = %s,
                group_id = COALESCE(group_id, %s),
                scope = COALESCE(scope, %s)
            WHERE transaction_id = %s
              AND {not_an_advance}
            """.format(not_an_advance=NOT_AN_ADVANCE_SQL),
            (personal_user_id, group_id, resolved_scope, transaction_id),
        )
        self.conn.commit()

    def refile_rows(
        self,
        moves: list[tuple[str, str | None, str, str, str | None]],
        *,
        actor_user_id: str,
        group_id: str,
        reachable_owner_ids: list[str],
        include_shared: bool,
        ensure_period_open,
    ) -> list[dict]:


        if not moves:
            return []
        cursor = self.conn.cursor()
        results: list[dict] = []
        try:
            acquire_household_write_lock(cursor, [group_id], wait_ms=self._write_wait_ms)
            reach = access_predicate(user="%s", group="%s", include_shared=include_shared, many_users=True)
            for transaction_id, from_scope, from_owner, to_scope, to_owner in moves:
                cursor.execute(
                    f"""
                    SELECT scope, personal_user_id, advance_group_id, source, usage_date
                    FROM transaction_details
                    WHERE transaction_id = %s
                      AND COALESCE(deleted, FALSE) = FALSE
                      AND {reach}
                    FOR UPDATE
                    """,
                    (transaction_id, group_id, list(reachable_owner_ids)),
                )
                row = cursor.fetchone()
                if row is None:
                    raise RefileRowNotFoundError(transaction_id)
                scope, owner, advance_group_id, source, usage_date = row
                if advance_group_id is not None:
                    raise Refusal("advance_not_refiled")
                if scope == to_scope and (to_scope == "shared" or owner == to_owner):
                    results.append({"transaction_id": transaction_id, "scope": scope, "owner_user_id": owner, "changed": False})
                    continue
                if scope != from_scope or owner != from_owner:
                    raise Refusal("row_moved")
                if to_scope == "shared" and not include_shared:
                    raise Refusal("shared_ledger_hidden")
                ensure_period_open(source, usage_date)
                cursor.execute(
                    f"""
                    UPDATE transaction_details
                    SET scope = %s,
                        personal_user_id = CASE WHEN %s = 'personal' THEN %s ELSE personal_user_id END,
                        is_edited = TRUE
                    WHERE transaction_id = %s
                      AND COALESCE(deleted, FALSE) = FALSE
                      AND {NOT_AN_ADVANCE_SQL}
                      AND scope IS NOT DISTINCT FROM %s
                      AND personal_user_id = %s
                    RETURNING scope, personal_user_id
                    """,
                    (to_scope, to_scope, to_owner, transaction_id, from_scope, from_owner),
                )
                written = cursor.fetchone()
                if written is None:
                    raise Refusal("row_moved")
                cursor.execute(
                    """
                    INSERT INTO transaction_ownership_events
                        (group_id, transaction_id, actor_user_id, from_scope, from_owner, to_scope, to_owner)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (group_id, transaction_id, actor_user_id, from_scope, from_owner, written[0], written[1]),
                )
                results.append({
                    "transaction_id": transaction_id, "scope": written[0], "owner_user_id": written[1], "changed": True,
                })
        except Exception:
            self.conn.rollback()
            raise
        self.conn.commit()
        return results

    def category_is_active(self, group_id: str, category: str) -> bool:
        with self.conn.cursor() as cursor:
            cursor.execute(
                "SELECT 1 FROM category_catalog WHERE group_id = %s AND key = %s AND active",
                (group_id, category),
            )
            return cursor.fetchone() is not None

    def imported_merchant_name(self, transaction_id: str, *, group_id: str) -> str | None:


        with self.conn.cursor() as cursor:
            cursor.execute(
                "SELECT merchant_name FROM canonical_transactions WHERE transaction_id = %s AND group_id = %s",
                (transaction_id, group_id),
            )
            row = cursor.fetchone()
        return None if row is None else row[0]

    def imported_merchant_names(self, transaction_ids: list[str], *, group_id: str) -> dict[str, str]:


        if not transaction_ids:
            return {}
        with self.conn.cursor() as cursor:
            cursor.execute(
                "SELECT transaction_id, merchant_name FROM canonical_transactions"
                " WHERE transaction_id = ANY(%s) AND group_id = %s",
                (list(transaction_ids), group_id),
            )
            return {transaction_id: merchant_name for transaction_id, merchant_name in cursor.fetchall()}

    def apply_transaction_update(
        self,
        *,
        transaction_id: str,
        draft: TransactionDraft,
        personal_user_id: str,
        shared_group_id: str | None,
        include_shared: bool,
        learning: MerchantLearning | None = None,
    ) -> None:
        self.apply_transaction_updates(
            [(transaction_id, draft)],
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            include_shared=include_shared,
            learning=learning,
        )

    def apply_transaction_updates(
        self,
        updates: list[tuple[str, TransactionDraft]],
        *,
        personal_user_id: str,
        shared_group_id: str | None,
        include_shared: bool,
        learning: MerchantLearning | None = None,
    ) -> None:


        if not updates:
            return
        if not personal_user_id or not shared_group_id:

            raise LookupError(f"Transaction update conflict: {updates[0][0]}")
        cursor = self.conn.cursor()
        try:
            acquire_household_write_lock(cursor, [shared_group_id], wait_ms=self._write_wait_ms)

            moving = [transaction_id for transaction_id, draft in updates if draft.scope is not None]
            before = lock_ownership(cursor, transaction_ids=moving) if moving else []
            for transaction_id, draft in updates:
                self._execute_transaction_update(
                    cursor,
                    transaction_id=transaction_id,
                    draft=draft,
                    personal_user_id=personal_user_id,
                    shared_group_id=shared_group_id,
                    include_shared=include_shared,
                )
                if cursor.rowcount != 1:
                    self._refuse_a_flipped_sign(
                        cursor, transaction_id=transaction_id, amount=draft.amount,
                        personal_user_id=personal_user_id, shared_group_id=shared_group_id,
                        include_shared=include_shared,
                    )
                    raise LookupError(f"Transaction update conflict: {transaction_id}")


            self._stamp_written(cursor, [transaction_id for transaction_id, _ in updates], [shared_group_id])
            record_ownership_moves(cursor, before, group_id=shared_group_id, actor_user_id=personal_user_id)
            if learning is not None:
                self._write_merchant_learning(cursor, learning)
        except Exception:
            self.conn.rollback()
            raise
        self.conn.commit()

    @staticmethod
    def _write_merchant_learning(cursor, learning: MerchantLearning) -> None:


        cursor.execute(
            """
            INSERT INTO category_feedback
                (group_id, merchant_normalized, category, status, merchant_name, actor_user_id, updated_at)
            VALUES (%s, %s, %s, 'success', %s, %s, CURRENT_TIMESTAMP)
            ON CONFLICT (group_id, merchant_normalized, category) DO UPDATE
            SET status = 'success',
                merchant_name = EXCLUDED.merchant_name,
                actor_user_id = EXCLUDED.actor_user_id,
                updated_at = CURRENT_TIMESTAMP
            """,
            (learning.group_id, learning.merchant_key, learning.category, learning.merchant_name, learning.actor_user_id),
        )
        cursor.execute(
            """
            DELETE FROM category_feedback
            WHERE group_id = %s AND merchant_normalized = %s AND status = 'success' AND category <> %s
            """,
            (learning.group_id, learning.merchant_key, learning.category),
        )

    @staticmethod
    def _execute_transaction_update(
        cursor,
        *,
        transaction_id: str,
        draft: TransactionDraft,
        personal_user_id: str,
        shared_group_id: str | None,
        include_shared: bool,
    ) -> None:


        scope = draft.scope


        source = draft.source
        params: list = [
            draft.usage_date, draft.amount, draft.merchant, draft.merchant, draft.merchant,
            draft.category, draft.category, scope, source,
            scope, personal_user_id,
            shared_group_id, draft.amount, transaction_id,
        ]


        reach = PostgresTransactionRepository._access_filters(
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            params=params,
            include_shared=include_shared,
        )
        cursor.execute(
            f"""
            UPDATE transaction_details
            SET usage_date = %s,
                amount = %s,
                merchant = %s,
                merchant_normalized = UPPER(%s),
                -- The screen sends the merchant with every save, so its presence says nothing.
                -- The mark is set only when the value differs from what the row holds now, read
                -- in this same statement; surrounding blanks are not a difference (#374).
                merchant_override = CASE
                    WHEN NOT public.merchants_read_the_same(merchant, %s)
                    THEN 'person' ELSE merchant_override END,
                -- A draft that names no category leaves the row's own, and does
                -- not claim a person chose it. The BigQuery adapter has always
                -- written it this way; Postgres blanked the category whenever a
                -- caller sent only a scope (#183 review).
                category = COALESCE(%s, category),
                category_source = CASE WHEN %s IS NULL THEN category_source ELSE 'manual' END,
                scope = COALESCE(%s, scope),
                source = COALESCE(%s, source),
                -- Who a row belongs to changes when the row becomes personal,
                -- not because somebody edited its merchant. Writing the editor
                -- in unconditionally moved a shared row's owner to whoever
                -- touched it last, and with it the settlement it counts toward.
                personal_user_id = CASE
                    WHEN COALESCE(%s, scope) = 'personal' THEN %s
                    ELSE personal_user_id
                END,
                group_id = COALESCE(group_id, %s),
                is_edited = TRUE
            WHERE {SAME_SIGN_SQL}
              AND transaction_id = %s
              AND COALESCE(deleted, FALSE) = FALSE
              AND {NOT_AN_ADVANCE_SQL}
              AND {" AND ".join(reach) if reach else "FALSE"}
            """,
            params,
        )

    def record_category_feedback_bulk(
        self,
        items: list[dict],
        *,
        personal_user_id: str,
        shared_group_id: str | None,
        include_shared: bool,
    ) -> int:


        if not items:
            return 0
        if not personal_user_id or not shared_group_id:
            return 0
        cursor = self.conn.cursor()
        acquire_household_write_lock(cursor, [shared_group_id], wait_ms=self._write_wait_ms)


        reach = access_predicate(
            user="source.actor_user_id",
            group="source.actor_group_id",
            table="target",
            include_shared=include_shared,
        )
        execute_values(
            cursor,
            f"""
            UPDATE transaction_details AS target
            -- A row with no category keeps having none. Writing 'uncategorized'
            -- turned "nobody has classified this" into "a person chose 未分類",
            -- and spread that to every row of the same merchant (#183 review).
            SET category = COALESCE(source.category, target.category),
                category_source = CASE
                    WHEN source.category IS NULL THEN target.category_source
                    ELSE 'manual'
                END,
                category_feedback_status = source.status,
                category_feedback_updated_at = CURRENT_TIMESTAMP,
                is_edited = TRUE
            FROM (VALUES %s) AS source(
                merchant_normalized, category, status, actor_user_id, actor_group_id
            )
            WHERE target.merchant_normalized = source.merchant_normalized
              AND COALESCE(target.deleted, FALSE) = FALSE
              AND target.{NOT_AN_ADVANCE_SQL}
              AND {reach}
            """,
            [
                (
                    item["merchant_normalized"], item.get("category") or None, item["status"],
                    personal_user_id, shared_group_id,
                )
                for item in items
            ],
        )
        updated = cursor.rowcount
        self.conn.commit()
        return updated

    @staticmethod
    def _to_transaction(row) -> Transaction:
        return Transaction(
            id=row[0],
            transaction_id=row[1],
            message_id=row[2],
            source=row[3],
            source_record_id=row[4],
            usage_date=row[5],
            amount=int(row[6]),
            merchant=row[7],
            is_edited=bool(row[8]),
            merchant_normalized=row[9],
            category=row[10],
            category_source=row[11],
            category_score=float(row[12]) if row[12] is not None else None,
            needs_review=bool(row[13]),
            scope=row[14],
            category_feedback_status=row[15],
            category_feedback_updated_at=row[16],
            deleted=bool(row[17]),
            deleted_at=row[18],
            deletion_reason=row[19],
            settlement_status=row[20] if len(row) > 20 else None,
            settlement_override=row[21] if len(row) > 21 else None,
            advance_group_id=row[22] if len(row) > 22 else None,
            advance_payer_user_id=row[23] if len(row) > 23 else None,
            personal_user_id=row[24] if len(row) > 24 else None,
        )

    @staticmethod
    def _projection_row_tuple(row: dict) -> tuple:
        if not row.get("personal_user_id") or not row.get("group_id"):
            raise RowWithoutOwnerError(
                f"{row.get('transaction_id')}: a row needs its user and group before it is written"
            )
        category_score = row.get("category_score")
        normalized_score = None if category_score is None else float(category_score)
        return (
            row["transaction_id"],
            row.get("message_id") or row.get("source_record_id"),
            row["source"],
            row.get("source_record_id"),
            row["occurred_at"],
            row["amount"],
            row["merchant_name"],
            bool(row.get("is_edited", False)),
            row.get("merchant_normalized") or row["merchant_name"],
            row.get("category"),
            row.get("category_source"),
            normalized_score,
            bool(row.get("needs_review", False)),
            row.get("scope"),
            row.get("personal_user_id"),
            row.get("group_id"),
            row.get("category_feedback_status"),
            row.get("category_feedback_updated_at"),
            bool(row.get("deleted", False)),
            row.get("deleted_at"),
            row.get("deletion_reason"),
            row.get("settlement_status"),
            row.get("settlement_override"),
            row.get("advance_group_id"),
            row.get("advance_payer_user_id"),
        )

    @staticmethod
    def _base_select_query() -> str:


        return """
            SELECT
                id,
                transaction_id,
                message_id,
                source,
                source_record_id,
                usage_date,
                amount,
                merchant,
                is_edited,
                merchant_normalized,
                category,
                category_source,
                category_score,
                needs_review,
                scope,
                category_feedback_status,
                category_feedback_updated_at,
                COALESCE(deleted, FALSE) AS deleted,
                deleted_at,
                deletion_reason,
                settlement_status,
                settlement_override,
                advance_group_id,
                advance_payer_user_id,
                personal_user_id
            FROM transaction_details
        """

    @staticmethod
    def _access_filters(
        *,
        personal_user_id: str | None,
        shared_group_id: str | None,
        params: list,
        include_shared: bool,
    ) -> list[str]:


        if not personal_user_id or not shared_group_id:
            return ["FALSE"]
        params.extend([shared_group_id, personal_user_id])
        return [access_predicate(user="%s", group="%s", include_shared=include_shared)]
