

from __future__ import annotations

import hashlib

from src.infrastructure import origin_stamp
from src.modules.nl_reconciliation.effects import MARK_AS_STATEMENT
from src.modules.nl_reconciliation.failure import ApplicationFailedError
from src.modules.nl_statement.writer import SOURCE
from src.modules.transactions.ownership_events import lock_ownership, record_ownership_moves
from src.modules.transactions.repository import NOT_AN_ADVANCE_SQL
from src.security.access_predicate import access_predicate
from src.security.models import AccessContext


DELETION_REASON = "absent_from_statement"


_LIVE_ROW = "td.group_id = %(group_id)s AND COALESCE(td.deleted, FALSE) = FALSE"


_STAGE = "ledger_rows"


def writable_sql(access: AccessContext, params: dict) -> str:


    params["viewer"] = access.user_id
    params["viewer_group"] = access.group_id
    return access_predicate(
        user="%(viewer)s", group="%(viewer_group)s", table="td", include_shared=access.display.show_shared
    )


def transaction_id_for(*, plan_id: str, line: int) -> str:


    return hashlib.sha256(f"nl_reconciliation_create|{plan_id}|{int(line)}".encode("ascii")).hexdigest()[:32]


def _same_set(written, wanted) -> None:
    if sorted(int(row[0]) for row in written) != sorted(int(detail_id) for detail_id in wanted):
        raise ApplicationFailedError(_STAGE)


def retire_absent_rows(cursor, *, access: AccessContext, detail_ids) -> None:
    wanted = sorted({int(detail_id) for detail_id in detail_ids})
    if not wanted:
        return
    params: dict = {"ids": wanted, "group_id": access.group_id, "deleted_because": DELETION_REASON}
    writable = writable_sql(access, params)
    cursor.execute(
        f"""
        UPDATE transaction_details AS td
        SET deleted = TRUE,
            deleted_at = timezone('UTC', now()),
            deletion_reason = %(deleted_because)s
        WHERE td.id = ANY(%(ids)s) AND {_LIVE_ROW} AND {writable}
          -- 立替の行（advance_group_id を持つ行）は消さない。立替の入口と同じ 1 つの式で外す。
          AND td.{NOT_AN_ADVANCE_SQL}
        RETURNING td.id
        """,
        params,
    )
    _same_set(cursor.fetchall(), wanted)


def release_line_adoptions(cursor, *, access: AccessContext, assignments, retired: bool) -> set:


    assignments = list(assignments)
    if not assignments:
        return set()
    params: dict = {
        "retired": bool(retired),
        "ids": [int(detail_id) for detail_id, _ in assignments],
        "line_ids": [int(line_id) for _, line_id in assignments],
        "group_id": access.group_id,
        "as_statement": MARK_AS_STATEMENT,
    }
    writable = writable_sql(access, params)
    cursor.execute(
        f"""
        UPDATE transaction_details AS td
        SET adopted_statement_line_id = NULL,
            merchant_override = CASE
                WHEN td.merchant_override = %(as_statement)s THEN NULL
                ELSE td.merchant_override END
        FROM unnest(%(ids)s::bigint[], %(line_ids)s::bigint[]) AS v (id, line_id)
        WHERE td.group_id = %(group_id)s AND td.adopted_statement_line_id = v.line_id AND td.id <> v.id
          AND COALESCE(td.deleted, FALSE) = %(retired)s
          AND {writable}
          -- 立替の行（advance_group_id を持つ行）には触らない。立替の入口と同じ 1 つの式で外す。
          AND td.{NOT_AN_ADVANCE_SQL}
        RETURNING td.id
        """,
        params,
    )
    return {int(row[0]) for row in cursor.fetchall()}


def adopt_statement_lines(cursor, *, access: AccessContext, currency: str, rows) -> None:


    rows = list(rows)
    if not rows:
        return
    columns = list(zip(*rows))
    params: dict = {
        "ids": [int(value) for value in columns[0]],
        "line_ids": [int(value) for value in columns[1]],
        "days": list(columns[2]),
        "amounts": [int(value) for value in columns[3]],
        "merchants": list(columns[4]),
        "marks": list(columns[5]),
        "scopes": list(columns[6]),
        "group_id": access.group_id,
        "currency": currency,
        "editor": access.user_id,
    }
    writable = writable_sql(access, params)

    before = lock_ownership(cursor, row_ids=[row_id for row_id, scope in zip(params["ids"], params["scopes"]) if scope])
    cursor.execute(
        f"""
        UPDATE transaction_details AS td
        SET adopted_statement_line_id = v.line_id,
            adopted_canonical_id = NULL,
            origin_usage_day = v.usage_day,
            origin_signed_amount = v.signed_amount,
            origin_currency = %(currency)s,
            merchant = COALESCE(v.merchant, td.merchant),
            merchant_normalized = CASE WHEN v.merchant IS NULL THEN td.merchant_normalized ELSE UPPER(v.merchant) END,
            merchant_override = COALESCE(v.mark, td.merchant_override),
            scope = COALESCE(v.scope, td.scope),
            personal_user_id = CASE WHEN v.scope = 'personal' THEN %(editor)s ELSE td.personal_user_id END,
            is_edited = COALESCE(td.is_edited, FALSE) OR v.scope IS NOT NULL
        FROM unnest(
            %(ids)s::bigint[], %(line_ids)s::bigint[], %(days)s::date[], %(amounts)s::bigint[],
            %(merchants)s::text[], %(marks)s::text[], %(scopes)s::text[]
        ) AS v (id, line_id, usage_day, signed_amount, merchant, mark, scope)
        WHERE td.id = v.id AND {_LIVE_ROW} AND {writable}
          -- 立替の行（advance_group_id を持つ行）は書かない。立替の入口と同じ 1 つの式で外す。
          AND td.{NOT_AN_ADVANCE_SQL}
        RETURNING td.id
        """,
        params,
    )
    _same_set(cursor.fetchall(), columns[0])
    record_ownership_moves(cursor, before, group_id=access.group_id, actor_user_id=access.user_id)


def insert_created_rows(cursor, *, access: AccessContext, currency: str, rows) -> dict:


    rows = list(rows)
    if not rows:
        return {}
    columns = list(zip(*rows))
    cursor.execute(
        """
        INSERT INTO transaction_details (
            transaction_id, message_id, source, source_record_id, usage_date, amount,
            merchant, merchant_normalized, scope, personal_user_id, group_id, deleted,
            merchant_override, adopted_statement_line_id, origin_usage_day, origin_signed_amount, origin_currency
        )
        SELECT v.transaction_id, v.transaction_id, %(source)s, v.transaction_id, v.usage_day, v.signed_amount,
               v.merchant, UPPER(v.merchant), v.scope, %(owner)s, %(group_id)s, FALSE,
               %(as_statement)s, v.line_id, v.usage_day, v.signed_amount, %(currency)s
        FROM unnest(
            %(transaction_ids)s::text[], %(line_ids)s::bigint[], %(days)s::date[], %(amounts)s::bigint[],
            %(merchants)s::text[], %(scopes)s::text[]
        ) AS v (transaction_id, line_id, usage_day, signed_amount, merchant, scope)
        RETURNING id, transaction_id
        """,
        {
            "transaction_ids": list(columns[0]),
            "line_ids": [int(value) for value in columns[1]],
            "days": list(columns[2]),
            "amounts": [int(value) for value in columns[3]],
            "merchants": list(columns[4]),
            "scopes": list(columns[5]),
            "source": SOURCE,
            "owner": access.user_id,
            "group_id": access.group_id,
            "currency": currency,
            "as_statement": MARK_AS_STATEMENT,
        },
    )
    written = cursor.fetchall()
    created = {transaction_id: int(detail_id) for detail_id, transaction_id in written}
    if sorted(created) != sorted(row[0] for row in rows):
        raise ApplicationFailedError(_STAGE)
    try:
        origin_stamp.stamp_origins(cursor, sorted(created.values()), group_ids=[access.group_id])
    except origin_stamp.OriginStampError as exc:

        raise ApplicationFailedError("origin_stamp", constraint=exc.constraint) from None
    return created


def insert_added_rows(cursor, *, access: AccessContext, rows) -> dict:


    rows = list(rows)
    if not rows:
        return {}
    columns = list(zip(*rows))
    cursor.execute(
        """
        INSERT INTO transaction_details (
            transaction_id, message_id, source, source_record_id, usage_date, amount,
            merchant, merchant_normalized, scope, personal_user_id, group_id, deleted,
            merchant_override, adopted_statement_line_id, origin_usage_day, origin_signed_amount, origin_currency
        )
        SELECT v.transaction_id, v.transaction_id, %(source)s, v.transaction_id, v.usage_day, v.signed_amount,
               v.merchant, UPPER(v.merchant), 'personal', %(owner)s, %(group_id)s, FALSE,
               %(as_statement)s, NULL, v.usage_day, v.signed_amount, %(currency)s
        FROM unnest(
            %(transaction_ids)s::text[], %(days)s::date[], %(amounts)s::bigint[], %(merchants)s::text[]
        ) AS v (transaction_id, usage_day, signed_amount, merchant)
        RETURNING id, transaction_id
        """,
        {
            "transaction_ids": list(columns[0]),
            "days": list(columns[1]),
            "amounts": [int(value) for value in columns[2]],
            "merchants": list(columns[3]),
            "source": SOURCE,
            "owner": access.user_id,
            "group_id": access.group_id,
            "currency": "JPY",
            "as_statement": MARK_AS_STATEMENT,
        },
    )
    written = cursor.fetchall()
    added = {transaction_id: int(detail_id) for detail_id, transaction_id in written}
    if sorted(added) != sorted(row[0] for row in rows):
        raise ApplicationFailedError(_STAGE)
    try:
        origin_stamp.stamp_origins(cursor, sorted(added.values()), group_ids=[access.group_id])
    except origin_stamp.OriginStampError as exc:
        raise ApplicationFailedError("origin_stamp", constraint=exc.constraint) from None
    return added
