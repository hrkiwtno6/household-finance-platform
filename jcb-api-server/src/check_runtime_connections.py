from __future__ import annotations

from uuid import uuid4

from src.infrastructure.bigquery import BigQueryGateway
from src.infrastructure.postgres import postgres_connection


def check_runtime_connections() -> None:
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            if cursor.fetchone()[0] != 1:
                raise RuntimeError("PostgreSQL health query returned an unexpected value")
            cursor.execute(
                """
                SELECT
                    transaction_id, message_id, source, source_record_id,
                    usage_date, amount, merchant, is_edited,
                    merchant_normalized, category, category_source,
                    category_score, needs_review, scope, personal_user_id,
                    category_feedback_status,
                    category_feedback_updated_at, deleted, deleted_at,
                    deletion_reason
                FROM transaction_details
                LIMIT 0
                """
            )
            cursor.execute(
                """
                SELECT
                    user_id, email, google_sub, display_name,
                    avatar_image_base64, group_id, active
                FROM users
                LIMIT 0
                """
            )
            cursor.execute(
                """
                SELECT group_id, group_name
                FROM groups
                LIMIT 0
                """
            )
            synthetic_transaction_id = f"runtime-healthcheck-{uuid4().hex}"
            cursor.execute(
                """
                INSERT INTO transaction_details (
                    transaction_id, message_id, source, source_record_id,
                    usage_date, amount, merchant, is_edited,
                    merchant_normalized, scope, personal_user_id, group_id, deleted
                ) VALUES (%s, %s, %s, %s, CURRENT_TIMESTAMP, 1, %s, FALSE, %s, %s, %s, %s, FALSE)
                """,
                (
                    synthetic_transaction_id,
                    synthetic_transaction_id,
                    "runtime_healthcheck",
                    synthetic_transaction_id,
                    "RUNTIME HEALTHCHECK",
                    "RUNTIME HEALTHCHECK",
                    "personal",

                    "runtime-healthcheck-user",
                    "runtime-healthcheck-group",
                ),
            )
        connection.rollback()
    print("PostgreSQL serving connection/schema/rollback-write: OK")

    rows = list(BigQueryGateway().query("SELECT 1 AS healthcheck"))
    if not rows or rows[0]["healthcheck"] != 1:
        raise RuntimeError("BigQuery health query returned an unexpected value")
    print("BigQuery warehouse connection: OK")


if __name__ == "__main__":
    check_runtime_connections()
