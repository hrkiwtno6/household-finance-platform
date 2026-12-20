from __future__ import annotations

import logging
import os
import hashlib
import json
import random
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from core.models import CanonicalTransaction, StagingTransaction

logger = logging.getLogger(__name__)


CONCURRENT_UPDATE_ABORT = "Transaction is aborted due to concurrent update"


COMMIT_ATTEMPTS = 5
_FIRST_PAUSE_SECONDS = 1.0


COMMIT_LOCK_WAIT_SECONDS = 300.0

_commit_locks: dict[str, threading.Lock] = {}
_commit_locks_guard = threading.Lock()


@contextmanager
def _commit_lock(target: str):


    with _commit_locks_guard:
        lock = _commit_locks.setdefault(target, threading.Lock())
    if not lock.acquire(timeout=COMMIT_LOCK_WAIT_SECONDS):
        raise TimeoutError(
            f"waited {COMMIT_LOCK_WAIT_SECONDS:g}s for another commit to {target} in this process to finish; "
            "nothing was written"
        )
    try:
        yield
    finally:
        lock.release()


def aborted_by_concurrent_update(error: BaseException) -> bool:
    return CONCURRENT_UPDATE_ABORT in str(error)


def _pause(seconds: float) -> None:
    time.sleep(seconds)


class BigQueryBatchWriter:
    def __init__(self, *, dataset: str, table: str, schema: list[tuple[str, str]], row_builder, client=None):
        self.project = os.environ.get("GCP_PROJECT_ID", "").strip()
        if not self.project:
            raise ValueError("GCP_PROJECT_ID is required for BigQuery batch storage")
        self.location = os.getenv("BIGQUERY_LOCATION", "asia-northeast1")
        self.pipeline_version = os.getenv("FINANCE_PIPELINE_VERSION", "0.1.0")
        self.dataset = dataset
        self.table = table
        self.schema = schema
        self.row_builder = row_builder
        if client is None:
            try:
                from google.cloud import bigquery
            except ImportError as exc:
                raise RuntimeError("google-cloud-bigquery is required for BigQuery batch storage") from exc
            client = bigquery.Client(project=self.project, location=self.location)
        self.client = client

    def save_batch(self, source: str, records: list, batch_id: str | None = None) -> str:
        return self.save_batches([(source, records, batch_id)])[0]

    def save_batches(self, batches: list[tuple[str, list, str | None]]) -> list[str]:
        staged = self.stage_batches(batches)
        if staged is None:
            return []
        try:
            staged.commit()
        finally:
            staged.discard()
        return staged.locations

    def stage_batches(self, batches: list[tuple[str, list, str | None]]):


        if not batches:
            return None
        target = f"{self.project}.{self.dataset}.{self.table}"
        temporary = f"{self.project}.{self.dataset}._load_{uuid4().hex}"
        now = datetime.now(timezone.utc)
        normalized = [(source, records, batch_id or uuid4().hex) for source, records, batch_id in batches]
        rows = [
            self.row_builder(record, run_id, now, self.pipeline_version)
            for _source, records, run_id in normalized for record in records
        ]
        try:
            self._load(temporary, rows)
        except Exception:
            self.client.delete_table(temporary, not_found_ok=True)
            raise
        return _StagedBatches(self, target, temporary, normalized)

    def _load(self, table_id: str, rows: list[dict]) -> None:
        from google.cloud import bigquery

        config = bigquery.LoadJobConfig(
            schema=[bigquery.SchemaField(name, type_) for name, type_ in self.schema],
            write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
        )
        self.client.load_table_from_json(rows, table_id, job_config=config, location=self.location).result()

    def _replace(self, target: str, temporary: str, source: str, run_id: str) -> None:
        self._replace_many(target, temporary, [(source, [], run_id)])

    def _replace_many(self, target: str, temporary: str, batches: list[tuple[str, list, str]]) -> None:
        from google.cloud import bigquery

        config = bigquery.QueryJobConfig(query_parameters=[
            bigquery.ArrayQueryParameter("sources", "STRING", [item[0] for item in batches]),
            bigquery.ArrayQueryParameter("run_ids", "STRING", [item[2] for item in batches]),
        ])
        columns = ", ".join(f"`{name}`" for name, _type in self.schema)
        statement = f"""
            BEGIN TRANSACTION;
            DELETE FROM `{target}` AS target_row
            WHERE EXISTS (
              SELECT 1
              FROM UNNEST(GENERATE_ARRAY(0, ARRAY_LENGTH(@sources) - 1)) AS position
              WHERE target_row.source = @sources[OFFSET(position)]
                AND target_row.run_id = @run_ids[OFFSET(position)]
            );
            INSERT INTO `{target}` ({columns}) SELECT {columns} FROM `{temporary}`;
            COMMIT TRANSACTION;
            """


        with _commit_lock(target):
            for attempt in range(1, COMMIT_ATTEMPTS + 1):
                try:
                    self.client.query(statement, job_config=config, location=self.location).result()
                    return
                except Exception as error:
                    if attempt == COMMIT_ATTEMPTS or not aborted_by_concurrent_update(error):
                        raise
                    seconds = _FIRST_PAUSE_SECONDS * 2 ** (attempt - 1) * random.uniform(0.5, 1.5)
                    logger.warning(
                        "BigQuery aborted the commit to %s for a concurrent update (attempt %d of %d); "
                        "issuing it again in %.1fs",
                        target, attempt, COMMIT_ATTEMPTS, seconds,
                    )
                    _pause(seconds)


class _StagedBatches:

    def __init__(self, writer, target: str, temporary: str, normalized: list) -> None:
        self._writer = writer
        self._target = target
        self._temporary = temporary
        self._normalized = normalized
        self._done = False

    @property
    def locations(self) -> list[str]:
        return [f"bigquery://{self._target}?run_id={run_id}" for _s, _r, run_id in self._normalized]

    def commit(self) -> None:
        self._writer._replace_many(self._target, self._temporary, self._normalized)
        self._done = True

    def discard(self) -> None:
        self._writer.client.delete_table(self._temporary, not_found_ok=True)


STAGING_SCHEMA = [
    ("loaded_date", "DATE"), ("loaded_at", "TIMESTAMP"), ("run_id", "STRING"),
    ("source", "STRING"), ("source_record_id", "STRING"), ("occurred_at_raw", "STRING"),
    ("merchant_raw", "STRING"), ("amount_raw", "STRING"), ("payload", "JSON"),
    ("owner_user_id", "STRING"),
    ("pipeline_version", "STRING"),
]

RAW_SCHEMA = [
    ("ingested_date", "DATE"), ("ingested_at", "TIMESTAMP"), ("file_id", "STRING"),
    ("source", "STRING"), ("source_record_id", "STRING"), ("payload", "JSON"),
    ("owner_user_id", "STRING"),
    ("payload_checksum", "STRING"), ("parser_version", "STRING"), ("run_id", "STRING"),
    ("pipeline_version", "STRING"),
]

CANONICAL_SCHEMA = [
    ("occurred_date", "DATE"), ("loaded_at", "TIMESTAMP"), ("run_id", "STRING"),
    ("transaction_id", "STRING"), ("source", "STRING"), ("account_id", "STRING"),
    ("account_name", "STRING"), ("occurred_at", "TIMESTAMP"), ("merchant_name", "STRING"),
    ("amount", "NUMERIC"), ("currency", "STRING"), ("category", "STRING"),
    ("cashflow_group", "STRING"), ("source_record_id", "STRING"),
    ("category_source", "STRING"), ("category_score", "FLOAT64"),
    ("needs_review", "BOOL"), ("scope", "STRING"), ("owner_user_id", "STRING"),


    ("settlement_status", "STRING"),
    ("pipeline_version", "STRING"),
]

MART_SCHEMA = [
    ("generated_date", "DATE"), ("loaded_at", "TIMESTAMP"), ("run_id", "STRING"),
    ("source", "STRING"), ("month", "DATE"), ("cashflow_group", "STRING"),
    ("category", "STRING"), ("amount", "NUMERIC"), ("transaction_count", "INT64"),
    ("pipeline_version", "STRING"),
]


def _staging_row(record: StagingTransaction, run_id: str, now: datetime, pipeline_version: str = "0.1.0") -> dict:
    return {
        "loaded_date": now.date().isoformat(), "loaded_at": now.isoformat(), "run_id": run_id,
        **record.to_dict(), "pipeline_version": pipeline_version,
    }


def _raw_row(record: StagingTransaction, run_id: str, now: datetime, pipeline_version: str = "0.1.0") -> dict:
    payload = record.to_dict()
    payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {
        "ingested_date": now.date().isoformat(), "ingested_at": now.isoformat(), "file_id": None,
        "source": record.source, "source_record_id": record.source_record_id, "payload": payload,
        "owner_user_id": record.owner_user_id,
        "payload_checksum": hashlib.sha256(payload_json.encode("utf-8")).hexdigest(),
        "parser_version": record.source, "run_id": run_id, "pipeline_version": pipeline_version,
    }


def _canonical_row(record: CanonicalTransaction, run_id: str, now: datetime, pipeline_version: str = "0.1.0") -> dict:


    return {
        "occurred_date": record.occurred_at.date().isoformat(),
        "loaded_at": now.isoformat(),
        "run_id": run_id,
        "transaction_id": record.transaction_id,
        "source": record.source,
        "account_id": record.account_id,
        "account_name": record.account_name,
        "occurred_at": record.occurred_at.isoformat(),
        "merchant_name": record.merchant_name,
        "amount": str(record.amount),
        "currency": record.currency,
        "category": record.category,
        "cashflow_group": record.cashflow_group,
        "source_record_id": record.source_record_id,
        "category_source": record.category_source,
        "category_score": record.category_score,
        "needs_review": record.needs_review,
        "owner_user_id": record.owner_user_id,
        "pipeline_version": pipeline_version,
    }


def _mart_row(record: dict, run_id: str, now: datetime, pipeline_version: str = "0.1.0") -> dict:
    return {
        "generated_date": now.date().isoformat(), "loaded_at": now.isoformat(), "run_id": run_id,
        "source": "all", "month": f"{record['month']}-01",
        "cashflow_group": record["cashflow_group"], "category": record["category"],
        "amount": str(record["amount"]), "transaction_count": int(record["transaction_count"]),
        "pipeline_version": pipeline_version,
    }


def bigquery_staging_writer(client=None) -> BigQueryBatchWriter:
    return BigQueryBatchWriter(
        dataset=os.getenv("BIGQUERY_STAGING_DATASET", "finance_staging"),
        table="transactions", schema=STAGING_SCHEMA, row_builder=_staging_row, client=client,
    )


def bigquery_raw_writer(client=None) -> BigQueryBatchWriter:
    return BigQueryBatchWriter(
        dataset=os.getenv("BIGQUERY_RAW_DATASET", "finance_raw"),
        table="source_records", schema=RAW_SCHEMA, row_builder=_raw_row, client=client,
    )


def bigquery_canonical_writer(client=None) -> BigQueryBatchWriter:
    return BigQueryBatchWriter(
        dataset=os.getenv("BIGQUERY_CORE_DATASET", "finance_core"),
        table="transactions", schema=CANONICAL_SCHEMA, row_builder=_canonical_row, client=client,
    )


def bigquery_mart_writer(client=None) -> BigQueryBatchWriter:
    return BigQueryBatchWriter(
        dataset=os.getenv("BIGQUERY_MART_DATASET", "finance_mart"),
        table="monthly_cashflow", schema=MART_SCHEMA, row_builder=_mart_row, client=client,
    )
