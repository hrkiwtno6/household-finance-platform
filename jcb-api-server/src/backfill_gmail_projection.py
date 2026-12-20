from __future__ import annotations

import argparse
import os
from pathlib import Path

from src.infrastructure.batch_owner import resolve_batch_owner
from src.infrastructure.finance_platform_client import FinancePlatformClient
from src.infrastructure.ingest_store import PostgresIngestStore
from src.infrastructure.household_write_lock import BATCH_WAIT_MS
from src.infrastructure.postgres import postgres_connection
from src.modules.payment_flow.paid_months import batch_paid_month_rule
from src.modules.projection.service import ProjectionSyncService, project_messages
from src.modules.transactions.repository import PostgresTransactionRepository


def backfill_gmail_projection(owner_email: str) -> dict:
    root = Path(os.getenv("FINANCE_PLATFORM_SOURCE_ROOT", "/app/finance-platform"))
    with postgres_connection() as connection:
        owner = resolve_batch_owner(connection, owner_email)

    messages = PostgresIngestStore().pending_messages(
        owner["user_id"], statuses=("ingested", "processed")
    )
    message_ids = sorted({message["message_id"] for message in messages})
    paid_months = batch_paid_month_rule()
    finance_platform = FinancePlatformClient(root)

    rows = project_messages(
        finance_platform, message_ids, owner_user_id=owner["user_id"], owner_group_id=owner["group_id"],
    )
    with postgres_connection() as connection:
        projected_count = ProjectionSyncService(
            PostgresTransactionRepository(connection, write_wait_ms=BATCH_WAIT_MS),
            finance_platform,
            paid_months=paid_months,
            owner_user_id=owner["user_id"],
            owner_group_id=owner["group_id"],
        ).sync_projected(rows)
    result = {
        "message_count": len(message_ids),
        "projected_count": projected_count,
    }
    print(
        "Gmail projection backfill completed: "
        f"messages={result['message_count']}, projected={result['projected_count']}"
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Project every ingested Gmail message of one user")
    parser.add_argument("--email", required=True, help="users.email of the mailbox owner")
    args = parser.parse_args()
    backfill_gmail_projection(args.email)


if __name__ == "__main__":
    main()
