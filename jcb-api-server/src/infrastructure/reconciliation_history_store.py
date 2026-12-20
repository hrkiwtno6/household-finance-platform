

from __future__ import annotations

import os

from src.infrastructure.bigquery import BigQueryGateway, ScalarQueryParameter


COLUMNS = [
    ("applied_date", "STRING", "DATE"),
    ("plan_id", "STRING", "STRING"),
    ("group_id", "STRING", "STRING"),
    ("asker_user_id", "STRING", "STRING"),
    ("statement_id", "INT64", "INT64"),
    ("statement_version_no", "INT64", "INT64"),
    ("payment_month", "STRING", "DATE"),
    ("applied_at", "STRING", "TIMESTAMP"),
    ("created_count", "INT64", "INT64"),
    ("updated_count", "INT64", "INT64"),
    ("unchanged_count", "INT64", "INT64"),
    ("deleted_count", "INT64", "INT64"),
    ("updates_declined", "INT64", "INT64"),
    ("deletes_kept", "INT64", "INT64"),
    ("deletes_withheld", "INT64", "INT64"),
    ("merchants_kept", "INT64", "INT64"),
    ("lines_skipped", "INT64", "INT64"),
    ("events_json", "STRING", "STRING"),
    ("payload_schema", "INT64", "INT64"),
]


class HistoryStoreFailure(Exception):
    def __init__(self, kind: str):
        super().__init__(kind)
        self.history_failure_kind = kind


def _refuse_the_emulator_inside_cloud_run() -> None:


    if os.getenv("BIGQUERY_EMULATOR_ENDPOINT", "").strip() and (
        os.getenv("CLOUD_RUN_JOB") or os.getenv("K_SERVICE")
    ):
        raise RuntimeError("BIGQUERY_EMULATOR_ENDPOINT must not be set inside Cloud Run")


class BigQueryReconciliationHistory:


    def __init__(self, gateway: BigQueryGateway | None = None, *, table: str | None = None):
        _refuse_the_emulator_inside_cloud_run()
        self.gateway = gateway or BigQueryGateway()


        dataset = os.getenv("BIGQUERY_CORE_DATASET", "finance_core")
        self.table = f"{dataset}.statement_reconciliation_history"
        if hasattr(self.gateway, "table_id"):
            self.table = self.gateway.table_id("core", "statement_reconciliation_history")
        if table is not None:
            self.table = self.gateway.table_id("core", table)

    def _merge_sql(self) -> str:
        names = [name for name, _, _ in COLUMNS]
        selected = ", ".join(
            f"CAST(@{name} AS {sql_type}) AS {name}" if sql_type != param_type else f"@{name} AS {name}"
            for name, param_type, sql_type in COLUMNS
        )
        return (
            f"MERGE `{self.table}` AS target "
            f"USING (SELECT {selected}, CURRENT_TIMESTAMP() AS loaded_at) AS source "
            "ON target.plan_id = source.plan_id "
            f"WHEN NOT MATCHED THEN INSERT ({', '.join(names)}, loaded_at) "
            f"VALUES ({', '.join(f'source.{name}' for name in names)}, source.loaded_at)"
        )

    def put(self, row: dict, *, attempt: int) -> None:
        parameters = [ScalarQueryParameter(name, param_type, row[name]) for name, param_type, _ in COLUMNS]
        job_id = f"nlrh_{row['plan_id']}_{int(attempt)}"
        try:
            self.gateway.query(self._merge_sql(), query_parameters=parameters, job_id=job_id)
            counted = list(
                self.gateway.query(
                    f"SELECT COUNT(*) AS n FROM `{self.table}` WHERE plan_id = @plan_id",
                    query_parameters=[ScalarQueryParameter("plan_id", "STRING", row["plan_id"])],
                )
            )
        except Exception as exc:
            raise HistoryStoreFailure(_kind_of(exc)) from None
        if not counted or int(counted[0]["n"]) != 1:
            raise HistoryStoreFailure("duplicate_rows")


def _kind_of(exc: BaseException) -> str:
    try:
        from google.api_core import exceptions as google_errors
    except ImportError:
        return "unexpected"
    if isinstance(exc, (google_errors.BadRequest, google_errors.NotFound, google_errors.Forbidden)):
        return "bigquery_rejected"
    if isinstance(exc, (google_errors.GoogleAPICallError, google_errors.RetryError, TimeoutError, ConnectionError)):
        return "bigquery_unavailable"
    return "unexpected"
