from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import psycopg2

from src.domain.advance_sql import IS_AN_ADVANCE_SQL, NOT_AN_ADVANCE_SQL
from src.infrastructure.household_write_lock import (
    REQUEST_WAIT_MS,
    STATEMENT_LOCK_SQL,
    LedgerBusyError,
    is_busy,
    statement_lock_parameters,
)
from src.infrastructure.postgres import postgres_autocommit_connection, postgres_connection
from src.modules.payment_flow.card_index import SourceCardIndex
from src.security.access_predicate import access_predicate
from src.security.avatar_image import bounded_avatar, readable


@dataclass(frozen=True)
class BillingWindow:
    payment_id: str
    card_id: str
    source: str
    start_date: date
    end_date_exclusive: date


class PostgresPaymentScheduleRepository:
    def __init__(self, conn):
        self.conn = conn

    def list_group_rent_properties(self, *, group_id: str) -> list[dict[str, Any]]:


        cursor = self.conn.cursor()
        cursor.execute(
            """
            SELECT
                property.property_id,
                property.property_name,
                property.rent_amount,
                property.due_day,
                property.transfer_account_name,
                property.start_month,
                share.user_id,
                share.ratio_bp,
                member.display_name,
                COALESCE(member.active AND member.group_id = property.group_id, FALSE) AS is_member
            FROM rent_properties AS property
            LEFT JOIN rent_property_shares AS share ON share.property_id = property.property_id
            LEFT JOIN users AS member ON member.user_id = share.user_id
            WHERE property.group_id = %s
              AND property.active = TRUE
            ORDER BY property.property_id, share.user_id
            """,
            (group_id,),
        )
        properties: dict[str, dict[str, Any]] = {}
        for row in cursor.fetchall():
            prop = properties.setdefault(
                str(row[0]),
                {
                    "property_id": str(row[0]),
                    "property_name": str(row[1]),
                    "rent_amount": int(row[2]),
                    "due_day": int(row[3]),
                    "transfer_account_name": str(row[4]),
                    "start_month": row[5],
                    "shares": [],
                },
            )
            if row[6] is not None:
                prop["shares"].append(
                    {
                        "user_id": str(row[6]),
                        "ratio_bp": int(row[7]),
                        "display_name": str(row[8]) if row[8] is not None else None,
                        "is_member": bool(row[9]),
                    }
                )
        return list(properties.values())

    def list_active_group_card_ids(self, *, group_id: str) -> set[str]:


        cursor = self.conn.cursor()
        cursor.execute(
            """
            SELECT DISTINCT card.card_type_id
            FROM user_credit_cards AS card
            JOIN users AS member
              ON member.user_id = card.user_id
             AND member.active = TRUE
            WHERE card.active = TRUE
              AND member.group_id = %s
            ORDER BY card.card_type_id
            """,
            (group_id,),
        )
        return {str(row[0]) for row in cursor.fetchall()}

    def list_active_group_members(self, *, group_id: str) -> list[dict]:
        cursor = self.conn.cursor()
        cursor.execute(
            f"""
            SELECT user_id, group_id, display_name, {bounded_avatar("avatar_image_base64")}
            FROM users
            WHERE active = TRUE
              AND group_id = %s
            ORDER BY user_id
            """,
            (group_id,),
        )
        return [
            {
                "user_id": str(row[0]),
                "group_id": str(row[1]),
                "display_name": str(row[2]),
                "avatar_url": readable(row[3]),
            }
            for row in cursor.fetchall()
        ]

    def earliest_settled_usage_date(
        self,
        *,
        personal_user_id: str,
        shared_group_id: str,
        include_shared: bool,
    ) -> date | None:


        cursor = self.conn.cursor()
        cursor.execute(
            f"""
            SELECT MIN(usage_date)
            FROM transaction_details
            WHERE deleted = FALSE
              AND scope IN ('personal', 'shared')
              AND {access_predicate(user="%s", group="%s", include_shared=include_shared)}
              AND {SETTLES_SQL}
            """,
            (shared_group_id, personal_user_id),
        )
        row = cursor.fetchone()
        earliest = row[0] if row else None
        if earliest is None:
            return None
        return earliest.date() if isinstance(earliest, datetime) else earliest

    def aggregate_payment_windows(
        self,
        windows: list[BillingWindow],
        *,
        personal_user_ids: list[str],
        shared_group_id: str,
        include_shared: bool,
        viewer_user_id: str,
    ) -> list[dict]:


        if not windows or not personal_user_ids:
            return []
        values_sql = ", ".join(["(%s, %s, %s, %s, %s)"] * len(windows))
        params: list = []
        for window in windows:
            params.extend(
                [
                    window.payment_id,
                    window.card_id,
                    window.source,
                    window.start_date,
                    window.end_date_exclusive,
                ]
            )


        params.extend([shared_group_id, list(personal_user_ids), shared_group_id, shared_group_id, viewer_user_id])
        cursor = self.conn.cursor()
        cursor.execute(
            f"""
            WITH billing_windows (
                payment_id,
                card_id,
                source,
                start_date,
                end_date_exclusive
            ) AS (VALUES {values_sql}),
            owned_details AS (
                SELECT source, usage_date,
                       CASE WHEN {IS_AN_ADVANCE_SQL} THEN 'advance' ELSE scope END AS scope,
                       amount, personal_user_id
                FROM transaction_details
                WHERE deleted = FALSE
                  AND scope IN ('personal', 'shared')
                  AND (
                        ({NOT_AN_ADVANCE_SQL}
                         AND {access_predicate(user="%s", group="%s", include_shared=include_shared, many_users=True)})
                     OR (group_id = %s
                         AND advance_group_id IN (
                             SELECT mine.advance_group_id
                             FROM transaction_details AS mine
                             WHERE mine.group_id = %s
                               AND mine.personal_user_id = %s
                               AND mine.{IS_AN_ADVANCE_SQL}
                               AND mine.deleted = FALSE))
                  )
                  AND {SETTLES_SQL}
            )
            SELECT
                billing.payment_id,
                billing.card_id,
                details.scope,
                CASE WHEN details.scope IN ('personal', 'advance') THEN details.personal_user_id END AS owner_user_id,
                SUM(details.amount) AS total_amount,
                COUNT(*) AS transaction_count
            FROM billing_windows AS billing
            JOIN owned_details AS details
              ON details.source = billing.source
             AND details.usage_date >= billing.start_date
             AND details.usage_date < billing.end_date_exclusive
            GROUP BY billing.payment_id, billing.card_id, details.scope, 4
            ORDER BY billing.payment_id, details.scope, 4
            """,
            params,
        )
        return [
            {
                "payment_id": str(row[0]),
                "card_id": str(row[1]),
                "scope": str(row[2]),
                "owner_user_id": row[3],
                "total_amount": int(row[4]),
                "transaction_count": int(row[5]),
            }
            for row in cursor.fetchall()
        ]


SETTLES_SQL = (
    "(advance_payer_user_id IS NULL OR advance_payer_user_id <> personal_user_id OR amount <= 0) "
    "AND COALESCE(settlement_override, "
    "CASE WHEN settlement_status = 'unreconciled' THEN 'exclude' ELSE 'include' END) = 'include'"
)


def payment_card_configs(index: SourceCardIndex) -> list[dict[str, Any]]:


    configs = []
    for card in index.cards:
        config = dict(card.payment)
        config.pop("source_label", None)
        config["source_labels"] = [card.label, *sorted(set(card.sources) - {card.label})]
        configs.append(config)
    return configs


def load_payment_statuses(group_id: str, *, conn=None) -> list[dict[str, str]]:


    if not group_id:
        return []


    if conn is not None:
        return _read_payment_statuses(conn, group_id)
    with postgres_connection() as owned:
        return _read_payment_statuses(owned, group_id)


def _read_payment_statuses(conn, group_id: str) -> list[dict[str, str]]:
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT payment_id, status, updated_at
        FROM payment_statuses
        WHERE group_id = %s
        ORDER BY payment_id
        """,
        (group_id,),
    )
    return [
        {"payment_id": str(row[0]), "status": str(row[1]), "updated_at": row[2].isoformat()}
        for row in cursor.fetchall()
    ]


def save_payment_status(group_id: str, payment_id: str, status: str, updated_by: str) -> dict[str, str]:
    if not group_id or not updated_by:
        raise RuntimeError("a payment status needs the group and the person recording it")
    rent_property_id, rent_month = _parse_rent_payment_id(payment_id)


    with postgres_autocommit_connection() as conn:
        cursor = conn.cursor()
        failure = None
        try:
            cursor.execute(
                f"""
                INSERT INTO payment_statuses (group_id, payment_id, status, updated_by, updated_at)
                SELECT %s, %s, %s, %s, CURRENT_TIMESTAMP
                FROM {STATEMENT_LOCK_SQL}
                WHERE %s::text IS NULL OR EXISTS (
                    SELECT 1 FROM rent_properties AS property
                    WHERE property.property_id = %s
                      AND property.group_id = %s
                      AND property.active = TRUE
                      AND property.start_month <= %s::date
                )
                ON CONFLICT (group_id, payment_id) DO UPDATE
                    SET status = EXCLUDED.status,
                        updated_by = EXCLUDED.updated_by,
                        updated_at = CURRENT_TIMESTAMP
                RETURNING payment_id, status, updated_at
                """,
                (group_id, payment_id, status, updated_by,
                 *statement_lock_parameters(group_id, wait_ms=REQUEST_WAIT_MS),
                 rent_property_id, rent_property_id, group_id, rent_month),
            )
        except psycopg2.Error as exc:
            if not is_busy(exc):
                raise
            failure = LedgerBusyError()
        if failure is not None:

            raise failure from None


        row = cursor.fetchone()
        if row is None:


            raise PaymentNotFoundError()
        return {"payment_id": str(row[0]), "status": str(row[1]), "updated_at": row[2].isoformat()}


PAYMENT_NOT_FOUND = "Payment not found"


class PaymentNotFoundError(LookupError):


    def __init__(self) -> None:
        super().__init__(PAYMENT_NOT_FOUND)


RENT_PAYMENT_ID = re.compile(r"rent:([a-z0-9][a-z0-9-]{0,62}):([0-9]{4})-(0[1-9]|1[0-2])", re.ASCII)


def _parse_rent_payment_id(payment_id: str) -> tuple[str | None, date | None]:


    if not payment_id.startswith("rent:"):
        return None, None
    match = RENT_PAYMENT_ID.fullmatch(payment_id)
    if match is None:
        raise PaymentNotFoundError()
    return match.group(1), date(int(match.group(2)), int(match.group(3)), 1)


class PaymentFlowRepository:
    def __init__(self, conn=None):
        self._conn = conn

    def load_statuses(self, group_id: str) -> list[dict]:
        return load_payment_statuses(group_id, conn=self._conn)

    def save_status(self, group_id: str, payment_id: str, status: str, updated_by: str) -> dict:
        return save_payment_status(group_id, payment_id, status, updated_by)

    def load_held_card_ids(self, group_id: str) -> set[str]:
        if not group_id:
            return set()
        if self._conn is not None:
            return PostgresPaymentScheduleRepository(self._conn).list_active_group_card_ids(group_id=group_id)
        with postgres_autocommit_connection() as owned:
            return PostgresPaymentScheduleRepository(owned).list_active_group_card_ids(group_id=group_id)
