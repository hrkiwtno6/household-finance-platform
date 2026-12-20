

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta


@dataclass(frozen=True)
class StoredPlan:
    plan_id: str
    asker_user_id: str
    group_id: str
    card_id: str
    currency: str
    payment_month: date
    rule_version: str
    preview_version: int
    window_from: date
    window_to_exclusive: date
    lines: tuple[dict, ...]
    matching: dict
    population_digest: str
    blocked_reasons: tuple[str, ...]
    expires_at: datetime
    live: bool
    content_sha256: str
    parser_version: str

    decisions: dict
    patch_count: int


def drop_expired(cursor) -> None:


    cursor.execute(
        "DELETE FROM nl_reconciliation_plans WHERE plan_id IN ("
        "SELECT plan_id FROM nl_reconciliation_plans WHERE expires_at <= current_timestamp "
        "FOR UPDATE SKIP LOCKED)"
    )


def drop_for_asker(cursor, *, asker_user_id: str) -> None:
    cursor.execute("DELETE FROM nl_reconciliation_plans WHERE asker_user_id = %s", (asker_user_id,))


def recent_comparisons(cursor, *, asker_user_id: str) -> tuple[int, int, int]:


    cursor.execute(
        """
        SELECT count(*) FILTER (WHERE created_at > current_timestamp - interval '1 hour'),
               COALESCE(sum(line_count) FILTER (WHERE created_at > current_timestamp - interval '1 hour'), 0),
               COALESCE(sum(line_count), 0)
        FROM nl_reconciliation_comparisons
        WHERE asker_user_id = %s AND created_at > current_timestamp - interval '24 hours'
        """,
        (asker_user_id,),
    )
    count, lines_in_the_hour, lines_in_the_day = cursor.fetchone()
    return int(count), int(lines_in_the_hour), int(lines_in_the_day)


def record_comparison(
    cursor, *, asker_user_id: str, group_id: str, card_id: str, payment_month: date, line_count: int
) -> None:
    cursor.execute(
        "INSERT INTO nl_reconciliation_comparisons "
        "(asker_user_id, group_id, card_id, payment_month, line_count) VALUES (%s, %s, %s, %s, %s)",
        (asker_user_id, group_id, card_id, payment_month, line_count),
    )


def month_is_in_range(cursor, payment_month: date, *, months_back: int) -> bool:
    cursor.execute(
        "SELECT %s::date BETWEEN "
        "(date_trunc('month', current_timestamp) - make_interval(months => %s))::date "
        "AND (date_trunc('month', current_timestamp) + interval '1 month')::date",
        (payment_month, months_back),
    )
    return bool(cursor.fetchone()[0])


def period_has_closed(cursor, window_to_exclusive: date) -> bool:


    cursor.execute("SELECT %s::date <= current_timestamp::date", (window_to_exclusive,))
    return bool(cursor.fetchone()[0])


def insert(
    cursor,
    *,
    plan_id: str,
    asker_user_id: str,
    group_id: str,
    card_id: str,
    currency: str,
    payment_month: date,
    content_sha256: str,
    parser_version: str,
    rule_version: str,
    window_from: date,
    window_to_exclusive: date,
    lines: list[dict],
    matching: dict,
    population_digest: str,
    blocked_reasons: list[str],
    lifetime: timedelta,
) -> None:
    cursor.execute(
        """
        INSERT INTO nl_reconciliation_plans (
            plan_id, asker_user_id, group_id, card_id, currency, payment_month,
            content_sha256, parser_version, rule_version, window_from, window_to_exclusive,
            lines, matching, population_digest, blocked_reasons, state, expires_at
        ) VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s::jsonb, 'compared',
            current_timestamp + %s
        )
        """,
        (
            plan_id, asker_user_id, group_id, card_id, currency, payment_month,
            content_sha256, parser_version, rule_version, window_from, window_to_exclusive,
            json.dumps(lines, ensure_ascii=False), json.dumps(matching), population_digest,
            json.dumps(blocked_reasons), lifetime,
        ),
    )


def read(cursor, plan_id: str) -> StoredPlan | None:
    cursor.execute(
        """
        SELECT plan_id, asker_user_id, group_id, card_id, currency, payment_month, rule_version,
               preview_version, window_from, window_to_exclusive, lines, matching,
               population_digest, blocked_reasons, expires_at, expires_at > current_timestamp,
               content_sha256, parser_version, decisions, patch_count
        FROM nl_reconciliation_plans
        WHERE plan_id = %s
        """,
        (plan_id,),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return StoredPlan(
        plan_id=row[0],
        asker_user_id=row[1],
        group_id=row[2],
        card_id=row[3],
        currency=row[4],
        payment_month=row[5],
        rule_version=row[6],
        preview_version=int(row[7]),
        window_from=row[8],
        window_to_exclusive=row[9],
        lines=tuple(row[10] or ()),
        matching=dict(row[11] or {}),
        population_digest=row[12],
        blocked_reasons=tuple(row[13] or ()),
        expires_at=row[14],
        live=bool(row[15]),
        content_sha256=row[16],
        parser_version=row[17],
        decisions=dict(row[18] or {}),
        patch_count=int(row[19]),
    )


def live_plan_id_of(cursor, *, asker_user_id: str) -> str | None:


    cursor.execute(
        "SELECT plan_id FROM nl_reconciliation_plans "
        "WHERE asker_user_id = %s AND expires_at > current_timestamp "
        "FOR UPDATE NOWAIT",
        (asker_user_id,),
    )
    row = cursor.fetchone()
    return row[0] if row else None


def save_decisions(
    cursor,
    *,
    plan_id: str,
    asker_user_id: str,
    group_id: str,
    rule_version: str,
    expected_version: int,
    decisions: dict,
    max_patches: int,
) -> bool:


    cursor.execute(
        """
        UPDATE nl_reconciliation_plans
        SET decisions = %s::jsonb,
            preview_version = preview_version + 1,
            patch_count = patch_count + 1
        WHERE plan_id = %s
          AND asker_user_id = %s
          AND group_id = %s
          AND rule_version = %s
          AND preview_version = %s
          AND patch_count < %s
          AND expires_at > current_timestamp
        """,
        (
            json.dumps(decisions, ensure_ascii=False), plan_id, asker_user_id, group_id,
            rule_version, expected_version, max_patches,
        ),
    )
    return cursor.rowcount == 1


def claim(cursor, *, plan_id: str, asker_user_id: str, group_id: str) -> bool:


    cursor.execute(
        "SELECT 1 FROM nl_reconciliation_plans WHERE plan_id = %s AND asker_user_id = %s AND group_id = %s "
        "FOR UPDATE",
        (plan_id, asker_user_id, group_id),
    )
    return cursor.fetchone() is not None


def drop_applied(cursor, *, plan_id: str, asker_user_id: str, group_id: str) -> bool:
    cursor.execute(
        "DELETE FROM nl_reconciliation_plans WHERE plan_id = %s AND asker_user_id = %s AND group_id = %s",
        (plan_id, asker_user_id, group_id),
    )
    return cursor.rowcount == 1
