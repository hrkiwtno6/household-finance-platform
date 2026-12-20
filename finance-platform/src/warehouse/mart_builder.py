from __future__ import annotations

import json
from pathlib import Path

from core.models import CanonicalTransaction
from core.utils import read_jsonl
from transforms.source_priority import deduplicate_canonical_records
from warehouse.error_details import find_unmatched_refunds, valid_for_cashflow
from warehouse.monthly_rollup import build_monthly_cashflow


def read_canonical_exports(export_dir: Path) -> list[CanonicalTransaction]:
    records: list[CanonicalTransaction] = []
    for path in sorted(export_dir.glob("*_canonical.jsonl")):
        records.extend(CanonicalTransaction.from_dict(row) for row in read_jsonl(path))
    return deduplicate_canonical_records(records)


def write_monthly_cashflow(export_dir: Path, records: list[CanonicalTransaction]) -> Path:
    export_dir.mkdir(parents=True, exist_ok=True)
    path = export_dir / "monthly_cashflow.json"
    path.write_text(
        json.dumps(build_monthly_cashflow(valid_for_cashflow(records)), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path


def write_error_transactions(export_dir: Path, records: list[CanonicalTransaction]) -> Path:
    export_dir.mkdir(parents=True, exist_ok=True)
    path = export_dir / "error_transactions.json"
    path.write_text(
        json.dumps(find_unmatched_refunds(records), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path


def rebuild_monthly_cashflow(
    canonical_export_dir: Path,
    mart_export_dir: Path,
    *,
    mart_writer=None,
    run_id: str | None = None,
) -> Path:
    records = read_canonical_exports(canonical_export_dir)
    write_error_transactions(mart_export_dir, records)
    path = write_monthly_cashflow(mart_export_dir, records)
    if mart_writer is not None:
        mart_writer.save_batch(
            "all",
            build_monthly_cashflow(valid_for_cashflow(records)),
            run_id,
        )
    return path
