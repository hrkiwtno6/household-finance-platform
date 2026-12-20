from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import os
from typing import Iterable

from src.infrastructure.data_backend import BigQuerySettings, bigquery_settings


class BigQueryDependencyError(RuntimeError):
    pass


@dataclass(frozen=True)
class ScalarQueryParameter:
    name: str
    type_: str
    value: object


@dataclass(frozen=True)
class ArrayQueryParameter:
    name: str
    array_type: str
    values: tuple[object, ...]


@lru_cache(maxsize=1)
def bigquery_client():
    emulator_endpoint = os.getenv("BIGQUERY_EMULATOR_ENDPOINT", "").strip()
    if emulator_endpoint and not emulator_endpoint.startswith(
        ("http://127.0.0.1:", "http://localhost:", "http://bigquery:")
    ):
        raise BigQueryDependencyError("BIGQUERY_EMULATOR_ENDPOINT must point to a local test endpoint")
    try:
        from google.cloud import bigquery
    except ImportError as exc:
        raise BigQueryDependencyError(
            "google-cloud-bigquery is required when DATA_BACKEND=bigquery"
        ) from exc

    settings = bigquery_settings()
    if emulator_endpoint:
        from google.api_core.client_options import ClientOptions
        from google.auth.credentials import AnonymousCredentials

        return bigquery.Client(
            project=settings.project_id,
            location=settings.location,
            client_options=ClientOptions(api_endpoint=emulator_endpoint),
            credentials=AnonymousCredentials(),
        )
    return bigquery.Client(project=settings.project_id, location=settings.location)


class BigQueryGateway:
    def __init__(self, *, client=None, settings: BigQuerySettings | None = None):
        self.client = client or bigquery_client()
        self.settings = settings or bigquery_settings()

    def query(
        self,
        sql: str,
        *,
        query_parameters: Iterable[ScalarQueryParameter | ArrayQueryParameter] = (),
        job_id: str | None = None,
    ):


        try:
            from google.cloud import bigquery
        except ImportError as exc:
            raise BigQueryDependencyError(
                "google-cloud-bigquery is required when DATA_BACKEND=bigquery"
            ) from exc

        native_parameters = []
        for parameter in query_parameters:
            if isinstance(parameter, ArrayQueryParameter):
                native_parameters.append(
                    bigquery.ArrayQueryParameter(parameter.name, parameter.array_type, list(parameter.values))
                )
            else:
                native_parameters.append(
                    bigquery.ScalarQueryParameter(parameter.name, parameter.type_, parameter.value)
                )
        job_config = bigquery.QueryJobConfig(
            query_parameters=native_parameters,
            maximum_bytes_billed=self.settings.maximum_bytes_billed,
            use_legacy_sql=False,
        )
        if job_id is None:
            return self.client.query(sql, job_config=job_config, location=self.settings.location).result()
        from google.api_core import exceptions as google_errors
        from google.api_core import retry as google_retry

        try:
            job = self.client.query(sql, job_config=job_config, location=self.settings.location, job_id=job_id)
        except google_errors.Conflict:


            lookup = google_retry.Retry(
                predicate=google_retry.if_exception_type(google_errors.NotFound), initial=0.5, maximum=8.0, timeout=60.0
            )
            job = lookup(self.client.get_job)(job_id, location=self.settings.location)
        return job.result()

    def table_id(self, layer: str, table_name: str) -> str:
        if not table_name or "`" in table_name or "." in table_name:
            raise ValueError("table_name must be an unqualified BigQuery identifier")
        return f"{self.settings.dataset_id(layer)}.{table_name}"

    def load_json_rows(self, table_id: str, rows: list[dict], *, schema: list[tuple[str, str]]):
        try:
            from google.cloud import bigquery
        except ImportError as exc:
            raise BigQueryDependencyError(
                "google-cloud-bigquery is required when DATA_BACKEND=bigquery"
            ) from exc
        job_config = bigquery.LoadJobConfig(
            schema=[bigquery.SchemaField(name, type_) for name, type_ in schema],
            write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
        )
        return self.client.load_table_from_json(
            rows,
            table_id,
            job_config=job_config,
            location=self.settings.location,
        ).result()

    def delete_table(self, table_id: str) -> None:
        self.client.delete_table(table_id, not_found_ok=True)
