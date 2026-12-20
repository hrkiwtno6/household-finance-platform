

from __future__ import annotations

from src.modules.nl_reconciliation import history_export


def _bigquery_store():
    from src.infrastructure.reconciliation_history_store import BigQueryReconciliationHistory

    return BigQueryReconciliationHistory()


def run(*, connect=None, store=None, limit: int = 50) -> int:
    options = {"limit": limit}
    if store is not None:
        options["store"] = store
    else:
        options["store_factory"] = _bigquery_store
    if connect is not None:
        options["connect"] = connect
    try:
        result = history_export.export_pending(**options)
    except Exception as exc:
        print(f"reconciliation_history_not_exported error={type(exc).__name__.lower()}")
        return 1
    print(f"reconciliation_history exported={result.exported} failed={result.failed} remaining={result.remaining}")
    for kind in sorted(set(result.kinds)):
        print(f"reconciliation_history_failure kind={kind} plans={result.kinds.count(kind)}")
    return 1 if result.failed else 0


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
