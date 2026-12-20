import psycopg2
import sys
import os
import time


INVALID_DB_URL_MARKERS = (
    "[YOUR-PASSWORD]",
    "<SUPABASE_DB_PASSWORD>",
    "<your-supabase-db-password>",
)

NON_RETRYABLE_ERROR_MARKERS = (
    "password authentication failed",
    "too many authentication failures",
)


def check_connection():

    db_url = os.getenv("DB_URL")
    max_retries = int(os.getenv("DB_CONNECT_MAX_RETRIES", "24"))
    retry_interval = float(os.getenv("DB_CONNECT_RETRY_INTERVAL_SECONDS", "5"))

    if not db_url:
        print("Error: DB_URL environment variable is not set.")
        sys.exit(1)
    if any(marker in db_url for marker in INVALID_DB_URL_MARKERS):
        print("Error: DB_URL contains a placeholder value. Configure jcb-api-server/.env before starting.")
        sys.exit(1)

    print(f"Connecting to DB: {db_url.split('@')[-1]}")

    for i in range(max_retries):
        try:
            conn = psycopg2.connect(db_url)
            conn.close()
            print("Successfully connected to PostgreSQL.")
            sys.exit(0)
        except Exception as e:
            print(f"Connection attempt {i + 1}/{max_retries} failed: {e}")
            error_text = str(e).lower()
            if any(marker in error_text for marker in NON_RETRYABLE_ERROR_MARKERS):
                print("FATAL: Authentication failed. Stop retrying to avoid database-side lockout.")
                sys.exit(1)
            if i < max_retries - 1:
                time.sleep(retry_interval)

    print("FATAL: Could not connect to PostgreSQL. Application will not start.")
    sys.exit(1)


def check_bigquery_connection():
    from src.infrastructure.bigquery import BigQueryGateway

    max_retries = int(os.getenv("DB_CONNECT_MAX_RETRIES", "24"))
    retry_interval = float(os.getenv("DB_CONNECT_RETRY_INTERVAL_SECONDS", "5"))
    print("Connecting to BigQuery...")
    for i in range(max_retries):
        try:
            rows = list(BigQueryGateway().query("SELECT 1 AS connected"))
            if not rows or rows[0]["connected"] != 1:
                raise RuntimeError("BigQuery connectivity query returned an unexpected result")
            print("Successfully connected to BigQuery.")
            sys.exit(0)
        except Exception as exc:
            print(f"Connection attempt {i + 1}/{max_retries} failed: {exc}")
            if i < max_retries - 1:
                time.sleep(retry_interval)
    print("FATAL: Could not connect to BigQuery. Application will not start.")
    sys.exit(1)


if __name__ == "__main__":
    check_connection()
