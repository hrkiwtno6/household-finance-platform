

from __future__ import annotations

import os

from core.bigquery_storage import bigquery_canonical_writer
from core.storage import CompositeBatchWriter


def canonical_writer_from_environment(primary):


    backend = os.getenv("FINANCE_DATA_BACKEND", os.getenv("DATA_BACKEND", "filesystem")).strip().lower()
    if backend not in {"filesystem", "postgres", "bigquery"}:
        raise ValueError("FINANCE_DATA_BACKEND must be filesystem, postgres, or bigquery")
    if backend == "bigquery":


        return CompositeBatchWriter(primary, [bigquery_canonical_writer()])
    return primary
