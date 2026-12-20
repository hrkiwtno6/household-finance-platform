from __future__ import annotations

import argparse
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import psycopg2
from psycopg2.extras import RealDictCursor

from src.infrastructure.bigquery import ArrayQueryParameter, BigQueryGateway


CORE_SCHEMA = [
    ("occurred_date", "DATE"), ("loaded_at", "TIMESTAMP"), ("run_id", "STRING"),
    ("transaction_id", "STRING"), ("source", "STRING"), ("account_id", "STRING"),
    ("account_name", "STRING"), ("occurred_at", "TIMESTAMP"),
    ("merchant_name", "STRING"), ("amount", "NUMERIC"), ("currency", "STRING"),
    ("category", "STRING"), ("cashflow_group", "STRING"),
    ("source_record_id", "STRING"), ("category_source", "STRING"),
    ("category_score", "FLOAT64"), ("needs_review", "BOOL"), ("scope", "STRING"),
    ("pipeline_version", "STRING"),
]
PIPELINE_VERSION = "legacy_supabase_core_backfill_v1"


def _read_active_transactions(connection) -> list[dict]:
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT transaction_id, source, source_record_id, usage_date, amount,
                   merchant, category, category_source, category_score,
                   needs_review, scope
            FROM public.transaction_details
            WHERE COALESCE(deleted, FALSE) = FALSE
              AND transaction_id IS NOT NULL
            ORDER BY transaction_id
            """
        )
        return [dict(row) for row in cursor.fetchall()]


def _metadata(root: Path) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    accounts = {}
    for path in (root / "metadata" / "source_definitions").glob("*.yaml"):
        definition = json.loads(path.read_text(encoding="utf-8"))
        account = definition.get("account", {})
        accounts[definition["source"]] = (
            account.get("account_id", definition["source"]),
            account.get("account_name", definition["source"]),
        )
    rules = json.loads(
        (root / "metadata" / "mappings" / "category_rules.yaml").read_text(encoding="utf-8")
    )
    cashflow_by_category = {
        rule["category"]: rule["cashflow_group"]
        for rule in rules.get("rules", [])
        if rule.get("category") and rule.get("cashflow_group")
    }
    return accounts, cashflow_by_category


def _core_rows(rows: list[dict], root: Path, *, loaded_at: datetime, run_id: str) -> list[dict]:
    accounts, cashflow_by_category = _metadata(root)
    result = []
    for row in rows:
        source = row.get("source") or "legacy_supabase"
        account_id, account_name = accounts.get(source, (source, source))
        category = row.get("category") or "uncategorized"
        cashflow_group = cashflow_by_category.get(category)
        if cashflow_group is None:
            cashflow_group = "income" if category in {"salary", "income_other"} else "variable_expense"
        occurred_at = row["usage_date"]
        if occurred_at.tzinfo is None:
            occurred_at = occurred_at.replace(tzinfo=timezone.utc)
        result.append({
            "occurred_date": occurred_at.date().isoformat(),
            "loaded_at": loaded_at.isoformat(),
            "run_id": run_id,
            "transaction_id": row["transaction_id"],
            "source": source,
            "account_id": account_id,
            "account_name": account_name,
            "occurred_at": occurred_at.astimezone(timezone.utc).isoformat(),
            "merchant_name": row["merchant"],
            "amount": str(row["amount"]),
            "currency": "JPY",
            "category": category,
            "cashflow_group": cashflow_group,
            "source_record_id": row.get("source_record_id") or row["transaction_id"],
            "category_source": row.get("category_source") or "legacy_supabase",
            "category_score": row.get("category_score"),
            "needs_review": bool(row.get("needs_review", False)),
            "scope": row.get("scope"),
            "pipeline_version": PIPELINE_VERSION,
        })
    return result


def _existing_ids(gateway: BigQueryGateway, transaction_ids: list[str]) -> set[str]:
    if not transaction_ids:
        return set()
    core = gateway.table_id("core", "transactions")
    rows = gateway.query(
        f"SELECT transaction_id FROM `{core}` WHERE transaction_id IN UNNEST(@transaction_ids)",
        query_parameters=[ArrayQueryParameter("transaction_ids", "STRING", tuple(transaction_ids))],
    )
    return {row["transaction_id"] for row in rows}


def _insert_missing(gateway: BigQueryGateway, rows: list[dict]) -> None:
    if not rows:
        return
    target = gateway.table_id("core", "transactions")
    temporary = gateway.table_id("staging", f"legacy_core_backfill_{uuid4().hex}")
    try:
        gateway.load_json_rows(temporary, rows, schema=CORE_SCHEMA)
        columns = [name for name, _type in CORE_SCHEMA]
        gateway.query(
            f"""
            MERGE `{target}` AS target
            USING `{temporary}` AS source
            ON target.transaction_id = source.transaction_id
            WHEN NOT MATCHED THEN INSERT ({', '.join(columns)})
            VALUES ({', '.join(f'source.{column}' for column in columns)})
            """
        )
    finally:
        gateway.delete_table(temporary)


def main() -> None:
    parser = argparse.ArgumentParser(description="Insert missing Supabase legacy transactions into BigQuery core")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    db_url = os.getenv("DB_URL", "").strip()
    if not db_url:
        raise RuntimeError("DB_URL is required")
    root = Path(os.getenv("FINANCE_PLATFORM_SOURCE_ROOT", "/app/finance-platform"))
    with psycopg2.connect(db_url) as connection:
        connection.set_session(readonly=True, autocommit=False)
        source_rows = _read_active_transactions(connection)
    gateway = BigQueryGateway()
    existing = _existing_ids(gateway, [row["transaction_id"] for row in source_rows])
    missing = [row for row in source_rows if row["transaction_id"] not in existing]
    print(f"supabase_active_count={len(source_rows)}")
    print(f"bigquery_matching_count={len(source_rows) - len(missing)}")
    print(f"missing_count={len(missing)}")
    print(f"missing_by_source={dict(sorted(Counter(row.get('source') for row in missing).items()))}")
    if not args.execute:
        return
    run_id = f"legacy-supabase-core-{uuid4()}"
    _insert_missing(
        gateway,
        _core_rows(missing, root, loaded_at=datetime.now(timezone.utc), run_id=run_id),
    )
    remaining = set(row["transaction_id"] for row in missing) - _existing_ids(
        gateway, [row["transaction_id"] for row in missing]
    )
    if remaining:
        raise RuntimeError(f"BigQuery core backfill verification failed: remaining={len(remaining)}")
    print(f"inserted_count={len(missing)}")
    print("backfill_verification=passed")


if __name__ == "__main__":
    main()
