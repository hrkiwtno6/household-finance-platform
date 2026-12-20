

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from src.modules.nl_reconciliation.failure import ApplicationFailedError

PAIRED = "paired"
CREATED = "created"
RESERVED = "reserved"
KEPT_BY_USER = "kept_by_user"
KEPT_DEPENDENT = "kept_dependent"


LINE_BASES = (PAIRED, CREATED, RESERVED)


@dataclass(frozen=True)
class SavedLink:


    detail_id: int
    basis: str
    usage_day: date | None
    signed_amount: int | None
    merchant: str | None
    occurrence: int | None


def read_saved(cursor, *, group_id: str, card_id: str, currency: str, payment_month: date) -> tuple[SavedLink, ...]:
    cursor.execute(
        """
        SELECT m.detail_id,
               m.basis,
               l.usage_day,
               l.signed_amount,
               l.merchant,
               l.occurrence
        FROM nl_statements AS s
        JOIN nl_statement_memberships AS m
          ON m.statement_id = s.id AND m.group_id = s.group_id AND m.released_at IS NULL
        LEFT JOIN nl_statement_lines AS l
          ON l.id = m.line_id AND l.statement_id = s.id AND l.group_id = s.group_id
        WHERE s.group_id = %s AND s.card_id = %s AND s.currency = %s AND s.payment_month = %s
        ORDER BY m.detail_id
        """,
        (group_id, card_id, currency, payment_month),
    )
    return tuple(
        SavedLink(
            detail_id=int(detail_id),
            basis=basis,
            usage_day=usage_day,
            signed_amount=int(signed_amount) if signed_amount is not None else None,
            merchant=merchant,
            occurrence=int(occurrence) if occurrence is not None else None,
        )
        for detail_id, basis, usage_day, signed_amount, merchant, occurrence in cursor.fetchall()
    )


@dataclass(frozen=True)
class RecordedStatement:

    statement_id: int
    version_no: int

    line_ids: dict


@dataclass(frozen=True)
class Membership:

    membership_id: int
    detail_id: int
    line_id: int | None
    basis: str


_STAGE = "statement_rows"


def occurrences(lines) -> dict:


    seen: dict = {}
    numbered: dict = {}
    for line in sorted(lines, key=lambda item: int(item["line"])):
        content = (line["usage_day"], int(line["amount"]), line["merchant"])
        numbered[int(line["line"])] = seen.get(content, 0)
        seen[content] = numbered[int(line["line"])] + 1
    return numbered


def record_statement(
    cursor,
    *,
    group_id: str,
    card_id: str,
    currency: str,
    payment_month: date,
    content_sha256: str,
    parser_version: str,
    lines,
) -> RecordedStatement:


    cursor.execute(
        "SELECT s.id FROM nl_statements AS s "
        "WHERE s.group_id = %s AND s.card_id = %s AND s.currency = %s AND s.payment_month = %s",
        (group_id, card_id, currency, payment_month),
    )
    row = cursor.fetchone()
    if row is None:
        cursor.execute(
            "INSERT INTO nl_statements (group_id, card_id, currency, payment_month) VALUES (%s, %s, %s, %s) RETURNING id",
            (group_id, card_id, currency, payment_month),
        )
        row = cursor.fetchone()
    statement_id = int(row[0])

    cursor.execute(
        "SELECT l.id, l.usage_day, l.signed_amount, l.merchant, l.occurrence FROM nl_statement_lines AS l "
        "WHERE l.statement_id = %s AND l.group_id = %s",
        (statement_id, group_id),
    )
    known = {
        (usage_day.isoformat(), int(signed_amount), merchant, int(occurrence)): int(line_id)
        for line_id, usage_day, signed_amount, merchant, occurrence in cursor.fetchall()
    }
    numbered = occurrences(lines)
    wanted = {
        int(line["line"]): (line["usage_day"], int(line["amount"]), line["merchant"], numbered[int(line["line"])])
        for line in lines
    }
    missing = sorted({content for content in wanted.values() if content not in known})
    if missing:
        cursor.execute(
            "INSERT INTO nl_statement_lines (statement_id, group_id, usage_day, signed_amount, merchant, occurrence) "
            "SELECT %(statement_id)s, %(group_id)s, v.usage_day, v.signed_amount, v.merchant, v.occurrence "
            "FROM unnest(%(days)s::date[], %(amounts)s::bigint[], %(merchants)s::text[], %(occurrences)s::integer[]) "
            "AS v (usage_day, signed_amount, merchant, occurrence) "
            "RETURNING id, usage_day, signed_amount, merchant, occurrence",
            {
                "statement_id": statement_id,
                "group_id": group_id,
                "days": [content[0] for content in missing],
                "amounts": [content[1] for content in missing],
                "merchants": [content[2] for content in missing],
                "occurrences": [content[3] for content in missing],
            },
        )
        inserted = cursor.fetchall()
        if len(inserted) != len(missing):
            raise ApplicationFailedError(_STAGE)
        for line_id, usage_day, signed_amount, merchant, occurrence in inserted:
            known[(usage_day.isoformat(), int(signed_amount), merchant, int(occurrence))] = int(line_id)
    line_ids = {ref: known[content] for ref, content in wanted.items()}

    cursor.execute(
        "SELECT v.id, v.version_no, v.content_sha256, v.parser_version "
        "FROM nl_statements AS s JOIN nl_statement_versions AS v ON v.statement_id = s.id "
        "WHERE s.id = %s AND s.group_id = %s ORDER BY v.version_no DESC LIMIT 1",
        (statement_id, group_id),
    )
    latest = cursor.fetchone()
    if latest is not None and latest[2] == content_sha256 and latest[3] == parser_version:
        return RecordedStatement(statement_id=statement_id, version_no=int(latest[1]), line_ids=line_ids)

    version_no = int(latest[1]) + 1 if latest is not None else 1
    cursor.execute(
        "INSERT INTO nl_statement_versions "
        "(statement_id, version_no, content_sha256, parser_version, line_count, signed_total) "
        "SELECT s.id, %s, %s, %s, %s, %s FROM nl_statements AS s WHERE s.id = %s AND s.group_id = %s RETURNING id",
        (
            version_no, content_sha256, parser_version, len(wanted),
            sum(int(line["amount"]) for line in lines), statement_id, group_id,
        ),
    )
    version = cursor.fetchone()
    if version is None:
        raise ApplicationFailedError(_STAGE)
    placed = sorted(line_ids.items())
    cursor.execute(
        "INSERT INTO nl_statement_version_lines (version_id, statement_id, line_no, line_id) "
        "SELECT %(version_id)s, s.id, v.line_no, v.line_id "
        "FROM unnest(%(line_nos)s::integer[], %(line_ids)s::bigint[]) AS v (line_no, line_id) "
        "JOIN nl_statements AS s ON s.id = %(statement_id)s AND s.group_id = %(group_id)s "
        "RETURNING line_no",
        {
            "version_id": int(version[0]),
            "statement_id": statement_id,
            "group_id": group_id,
            "line_nos": [ref for ref, _ in placed],
            "line_ids": [line_id for _, line_id in placed],
        },
    )
    if len(cursor.fetchall()) != len(placed):
        raise ApplicationFailedError(_STAGE)
    return RecordedStatement(statement_id=statement_id, version_no=version_no, line_ids=line_ids)


def live_memberships(cursor, *, statement_id: int, group_id: str) -> dict:
    cursor.execute(
        "SELECT m.id, m.detail_id, m.line_id, m.basis FROM nl_statement_memberships AS m "
        "WHERE m.statement_id = %s AND m.group_id = %s AND m.released_at IS NULL",
        (statement_id, group_id),
    )
    return {
        int(detail_id): Membership(
            membership_id=int(membership_id),
            detail_id=int(detail_id),
            line_id=int(line_id) if line_id is not None else None,
            basis=basis,
        )
        for membership_id, detail_id, line_id, basis in cursor.fetchall()
    }


def release_memberships(cursor, *, statement_id: int, group_id: str, membership_ids) -> None:
    wanted = sorted({int(membership_id) for membership_id in membership_ids})
    if not wanted:
        return
    cursor.execute(
        "UPDATE nl_statement_memberships SET released_at = current_timestamp "
        "WHERE id = ANY(%s) AND statement_id = %s AND group_id = %s AND released_at IS NULL RETURNING id",
        (wanted, statement_id, group_id),
    )
    if sorted(int(row[0]) for row in cursor.fetchall()) != wanted:
        raise ApplicationFailedError(_STAGE)


def insert_memberships(cursor, *, statement_id: int, group_id: str, plan_id: str, rows) -> None:
    rows = list(rows)
    if not rows:
        return
    cursor.execute(
        "INSERT INTO nl_statement_memberships (statement_id, group_id, detail_id, line_id, basis, day_diff, plan_id) "
        "SELECT %(statement_id)s, %(group_id)s, v.detail_id, v.line_id, v.basis, v.day_diff, %(plan_id)s "
        "FROM unnest(%(detail_ids)s::bigint[], %(line_ids)s::bigint[], %(bases)s::text[], %(day_diffs)s::smallint[]) "
        "AS v (detail_id, line_id, basis, day_diff) "
        "RETURNING id",
        {
            "statement_id": statement_id,
            "group_id": group_id,
            "plan_id": plan_id,
            "detail_ids": [int(detail_id) for detail_id, _, _, _ in rows],
            "line_ids": [line_id for _, line_id, _, _ in rows],
            "bases": [basis for _, _, basis, _ in rows],
            "day_diffs": [int(day_diff) for _, _, _, day_diff in rows],
        },
    )
    if len(cursor.fetchall()) != len(rows):
        raise ApplicationFailedError(_STAGE)
