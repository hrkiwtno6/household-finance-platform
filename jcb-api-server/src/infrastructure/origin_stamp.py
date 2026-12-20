

from __future__ import annotations

import psycopg2

_STAMP_SQL = "SELECT public.stamp_reconciliation_origins(%s::bigint[], %s::text[])"
_CHECK_SQL = "SELECT metric, n FROM public.check_reconciliation_origins(%s) WHERE must_be_zero AND n <> 0 ORDER BY metric"
_CHECK_OF_SQL = (
    "SELECT metric, n FROM public.check_reconciliation_origins_of(%s::bigint[]) "
    "WHERE must_be_zero AND n <> 0 ORDER BY metric"
)


class OriginStampError(RuntimeError):

    def __init__(self, reason: str, *, constraint: str | None = None) -> None:
        self.constraint = constraint
        super().__init__(reason if constraint is None else f"{reason} ({constraint})")


def _listed(values, what: str) -> list:
    if isinstance(values, (str, bytes)) or values is None:
        raise ValueError(f"pass {what} as a list; a bare string or None names nothing")
    return list(values)


def stamp_origins(cursor, detail_ids, *, group_ids) -> int:


    details = _listed(detail_ids, "the rows")
    if any(detail_id is None or isinstance(detail_id, bool) for detail_id in details):
        raise ValueError("the origin stamp needs the id of every row it is asked to stamp")
    households = _listed(group_ids, "the households")
    if not households or any(group_id is None or not str(group_id).strip() for group_id in households):

        raise ValueError("the origin stamp needs every household whose lock the caller holds")
    wanted = sorted({int(detail_id) for detail_id in details})
    if not wanted:
        return 0
    try:
        cursor.execute(_STAMP_SQL, (wanted, sorted({str(group_id) for group_id in households})))
        seen = cursor.fetchone()[0]
    except (psycopg2.IntegrityError, psycopg2.DataError) as exc:
        constraint = getattr(getattr(exc, "diag", None), "constraint_name", None)
        raise OriginStampError("the origin stamp was refused by the database", constraint=constraint) from None
    if seen != len(wanted):
        raise OriginStampError("the origin stamp did not find every row it was given")
    return seen


def stamp_rows_named(cursor, transaction_ids, *, group_ids) -> int:


    names = sorted({name for name in _listed(transaction_ids, "the rows") if name})
    households = _listed(group_ids, "the households")
    if not names:

        return 0
    if not households or any(group_id is None or not str(group_id).strip() for group_id in households):

        raise ValueError("the origin stamp needs every household whose lock the caller holds")
    households = sorted({str(group_id) for group_id in households})
    cursor.execute(
        "SELECT id FROM transaction_details WHERE transaction_id = ANY(%s) AND group_id = ANY(%s) ORDER BY id",
        (names, households),
    )
    return stamp_origins(cursor, [row[0] for row in cursor.fetchall()], group_ids=households)


def origin_differences(cursor, group_id: str | None) -> dict[str, int]:
    cursor.execute(_CHECK_SQL, (group_id,))
    return {metric: int(count) for metric, count in cursor.fetchall()}


def origin_differences_of(cursor, detail_ids) -> dict[str, int]:
    details = _listed(detail_ids, "the rows")
    if any(detail_id is None or isinstance(detail_id, bool) for detail_id in details):
        raise ValueError("the origin check needs the id of every row it is asked about")
    cursor.execute(_CHECK_OF_SQL, (sorted({int(detail_id) for detail_id in details}),))
    return {metric: int(count) for metric, count in cursor.fetchall()}
