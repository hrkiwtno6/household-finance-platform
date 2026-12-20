from __future__ import annotations

import os
from dataclasses import dataclass


class DataBackendConfigurationError(RuntimeError):
    pass


SUPPORTED_DATA_BACKENDS = frozenset({"postgres", "bigquery"})


def data_backend() -> str:
    value = os.getenv("DATA_BACKEND", "postgres").strip().lower()
    if value not in SUPPORTED_DATA_BACKENDS:
        choices = ", ".join(sorted(SUPPORTED_DATA_BACKENDS))
        raise DataBackendConfigurationError(f"DATA_BACKEND must be one of: {choices}")
    return value


SERVING_DATA_BACKENDS = frozenset({"postgres"})


def serving_data_backend() -> str:


    value = os.getenv("SERVING_DATA_BACKEND", "postgres").strip().lower()
    if value not in SERVING_DATA_BACKENDS:
        choices = ", ".join(sorted(SERVING_DATA_BACKENDS))
        raise DataBackendConfigurationError(
            f"SERVING_DATA_BACKEND must be one of: {choices}"
        )
    return value


def _positive_int(name: str, default: int) -> int:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise DataBackendConfigurationError(f"{name} must be an integer") from exc
    if value <= 0:
        raise DataBackendConfigurationError(f"{name} must be greater than 0")
    return value


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise DataBackendConfigurationError(f"{name} is not configured")
    return value


@dataclass(frozen=True)
class BigQuerySettings:
    project_id: str
    location: str
    raw_dataset: str
    staging_dataset: str
    core_dataset: str
    mart_dataset: str
    ops_dataset: str
    maximum_bytes_billed: int
    update_max_in_flight: int
    update_retry_max: int

    def dataset_id(self, layer: str) -> str:
        datasets = {
            "raw": self.raw_dataset,
            "staging": self.staging_dataset,
            "core": self.core_dataset,
            "mart": self.mart_dataset,
            "ops": self.ops_dataset,
        }
        try:
            dataset = datasets[layer]
        except KeyError as exc:
            raise DataBackendConfigurationError(f"Unknown BigQuery layer: {layer}") from exc
        return f"{self.project_id}.{dataset}"


def bigquery_settings() -> BigQuerySettings:
    return BigQuerySettings(
        project_id=_required("GCP_PROJECT_ID"),
        location=os.getenv("BIGQUERY_LOCATION", "asia-northeast1").strip() or "asia-northeast1",
        raw_dataset=os.getenv("BIGQUERY_RAW_DATASET", "finance_raw").strip() or "finance_raw",
        staging_dataset=os.getenv("BIGQUERY_STAGING_DATASET", "finance_staging").strip() or "finance_staging",
        core_dataset=os.getenv("BIGQUERY_CORE_DATASET", "finance_core").strip() or "finance_core",
        mart_dataset=os.getenv("BIGQUERY_MART_DATASET", "finance_mart").strip() or "finance_mart",
        ops_dataset=os.getenv("BIGQUERY_OPS_DATASET", "finance_ops").strip() or "finance_ops",
        maximum_bytes_billed=_positive_int("BQ_MAXIMUM_BYTES_BILLED", 100 * 1024 * 1024),
        update_max_in_flight=_positive_int("BQ_UPDATE_MAX_IN_FLIGHT", 2),
        update_retry_max=_positive_int("BQ_UPDATE_RETRY_MAX", 3),
    )
