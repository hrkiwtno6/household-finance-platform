from __future__ import annotations

import argparse
import os
from collections import defaultdict
from datetime import date
from decimal import Decimal

from psycopg2.extras import RealDictCursor, execute_values

from src.infrastructure.bigquery import BigQueryGateway
from src.infrastructure.household_write_lock import BATCH_WAIT_MS, acquire_household_write_lock
from src.infrastructure.origin_stamp import stamp_rows_named
from src.infrastructure.postgres import postgres_connection
from src.modules.payment_flow.paid_months import batch_paid_month_rule
from src.modules.transactions.repository import PostgresTransactionRepository


def _economic_key(row: dict) -> tuple:
    occurred_at = row.get("occurred_at") or row.get("usage_date")
    return (occurred_at.date(), abs(Decimal(str(row["amount"]))))


def classify(core_rows: list[dict], current_rows: list[dict]) -> tuple[list[tuple[str, str]], list[dict], list[dict]]:
    current_ids = {row["transaction_id"] for row in current_rows}
    current_by_record = {
        (row.get("source"), row.get("source_record_id")): row
        for row in current_rows if row.get("source_record_id")
    }
    current_by_economic_key = defaultdict(list)
    for row in current_rows:
        current_by_economic_key[_economic_key(row)].append(row)

    migrations, project, reconciled = [], [], []
    for row in core_rows:
        if row["transaction_id"] in current_ids:
            continue
        existing = current_by_record.get((row["source"], row["source_record_id"]))
        if existing:
            migrations.append((existing["transaction_id"], row["transaction_id"]))
            continue
        candidates = current_by_economic_key[_economic_key(row)]
        jcb_mail = [item for item in candidates if item.get("source") == "mail_jcb_notice_v1"]
        nl_mail = [item for item in candidates if item.get("source") == "mail_nl_notice_v1"]
        if row["source"] == "jcb_meisai_csv_v1" and len(jcb_mail) == 1:
            reconciled.append(row)
            continue
        if row["source"] == "nl_csv_v1" and len(nl_mail) == 1:
            reconciled.append(row)
            continue
        project.append(row)
    return migrations, project, reconciled


OLD_NL_SOURCE = "nl_csv_v1"
OLD_NL_USED_BEFORE = date(2026, 6, 1)


def skip_corrected_old_nl_rows(connection, core_rows: list[dict]) -> tuple[list[dict], int]:


    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass('public.old_nl_sign_corrections') IS NOT NULL")
        present = cursor.fetchall()
        if not present or not present[0][0]:
            return core_rows, 0
        cursor.execute(
            "SELECT ct.transaction_id FROM old_nl_sign_corrections c "
            "JOIN canonical_transactions ct ON ct.id = c.canonical_id"
        )
        corrected = {row[0] for row in cursor.fetchall()}
    if not corrected:
        return core_rows, 0

    def old_nl(row: dict) -> bool:
        occurred_at = row.get("occurred_at")
        day = occurred_at.date() if hasattr(occurred_at, "date") else None
        return row["transaction_id"] in corrected or (
            row.get("source") == OLD_NL_SOURCE and day is not None and day < OLD_NL_USED_BEFORE
        )

    kept = [row for row in core_rows if not old_nl(row)]
    return kept, len(core_rows) - len(kept)


def sync_core_to_supabase(*, connection, gateway, owner_email: str, execute: bool) -> dict[str, int]:
    if not owner_email:
        raise RuntimeError("GMAIL_OWNER_EMAIL is required")
    core_rows = [dict(row) for row in gateway.query(
        f"SELECT * EXCEPT(occurred_date, loaded_at, pipeline_version) FROM `{gateway.table_id('core', 'transactions')}`"
    )]
    if execute:

        paid_months = batch_paid_month_rule()
        with connection.cursor() as cursor:


            cursor.execute(
                "SELECT group_id FROM groups UNION SELECT group_id FROM transaction_details ORDER BY group_id"
            )
            households = [row[0] for row in cursor.fetchall()]
            acquire_household_write_lock(cursor, households, wait_ms=BATCH_WAIT_MS)
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("SELECT * FROM transaction_details WHERE COALESCE(deleted,FALSE)=FALSE")
        current_rows = [dict(row) for row in cursor.fetchall()]
        cursor.execute("SELECT user_id,group_id FROM users WHERE lower(email)=lower(%s) AND active=TRUE", (owner_email,))
        owners = cursor.fetchall()
    if len(owners) != 1:
        raise RuntimeError("Gmail owner not found or duplicated")
    if not owners[0]["group_id"]:
        raise RuntimeError("Gmail owner belongs to no group; every row needs one")
    core_rows, old_nl_skipped = skip_corrected_old_nl_rows(connection, core_rows)
    migrations, project, reconciled = classify(core_rows, current_rows)
    counts = {
        "id_migration_count": len(migrations),
        "projection_count": len(project),
        "source_priority_reconciled_count": len(reconciled),
    }
    if old_nl_skipped:

        counts["old_nl_skip_count"] = old_nl_skipped
    if not execute:
        connection.rollback()
        return counts
    if migrations:
        with connection.cursor() as cursor:
            execute_values(cursor, "UPDATE transaction_details AS t SET transaction_id=v.new_id FROM (VALUES %s) AS v(old_id,new_id) WHERE t.transaction_id=v.old_id", migrations)
            cursor.execute(
                "SELECT COUNT(*) FROM transaction_details WHERE transaction_id = ANY(%s)",
                ([new_id for _old_id, new_id in migrations],),
            )
            if cursor.fetchone()[0] != len(migrations):
                raise RuntimeError("Supabase transaction ID migration verification failed")

            stamp_rows_named(cursor, [new_id for _old_id, new_id in migrations], group_ids=households)
    owner_user_id, owner_group_id = owners[0]["user_id"], owners[0]["group_id"]
    projection_rows = []
    for row in project:
        scope = row.get("scope") or "personal"
        projection_rows.append({
            "transaction_id": row["transaction_id"], "message_id": row["run_id"],
            "source": row["source"], "source_record_id": row["source_record_id"],
            "occurred_at": row["occurred_at"], "amount": row["amount"],
            "merchant_name": row["merchant_name"], "merchant_normalized": row["merchant_name"].upper(),
            "category": row["category"], "category_source": row["category_source"],
            "category_score": row.get("category_score"), "needs_review": row["needs_review"],
            "scope": scope, "personal_user_id": owner_user_id,
            "group_id": owner_group_id,
        })
    PostgresTransactionRepository(connection, write_wait_ms=BATCH_WAIT_MS).sync_projection_rows(
        projection_rows, paid_months=paid_months,
    )
    connection.commit()
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Reconcile BigQuery core into Supabase current")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    owner_email = os.getenv("GMAIL_OWNER_EMAIL", "").strip()
    with postgres_connection() as connection:
        counts = sync_core_to_supabase(
            connection=connection,
            gateway=BigQueryGateway(),
            owner_email=owner_email,
            execute=args.execute,
        )
    for name, value in counts.items():
        print(f"{name}={value}")


if __name__ == "__main__":
    main()
