

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime
from typing import Iterable, Sequence

from src.security.access_predicate import access_predicate, household_row_predicate
from src.security.models import AccessContext


CARD_TYPE_ID = "nl"


POPULATION_CAP = 5000

VISIBLE = "visible"
HIDDEN = "hidden"
SHARED_NOT_SHOWN = "shared_not_shown"

HOLD_CARD_UNRESOLVED = "card_unresolved"
HOLD_ORIGINAL_UNKNOWN = "original_unknown"

EXCLUDED_KINDS = ("manual", "advance", "other_card", "other_currency", "other_statement")


MERCHANT_AS_ORIGINAL = "none"

DEPENDENT_LINE_ITEMS = "line_items"
DEPENDENT_RECEIPT = "receipt"


class CardNotRegisteredError(LookupError):


    def __init__(self, section_fingerprint: str) -> None:
        super().__init__("the statement's card is not registered for this member")
        self.section_fingerprint = section_fingerprint


@dataclass(frozen=True)
class ResolvedCard:
    card_id: str
    card_type_id: str
    label: str


@dataclass(frozen=True)
class Display:

    usage_date: datetime
    amount: int
    merchant: str
    category: str | None
    scope: str | None
    is_edited: bool

    merchant_overwritable: bool

    dependents: tuple[str, ...]


@dataclass(frozen=True)
class Member:

    detail_id: int
    usage_day: date
    signed_amount: int
    origin: str
    visibility: str


    writable: bool
    hold: str | None


    display: Display | None


@dataclass(frozen=True)
class Population:
    members: tuple[Member, ...]


    excluded: dict[str, int]


    excluded_ids: tuple[int, ...]
    truncated: bool


def section_fingerprint(card_info) -> str:


    seed = f"{card_info.masked_number}|{card_info.card_name}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]


def resolve_statement_card(connection, *, access: AccessContext, card_info) -> ResolvedCard:


    if card_info is None:
        return sole_statement_card(connection, access=access)
    fingerprint = section_fingerprint(card_info)
    cursor = connection.cursor()


    cursor.execute(
        """
        SELECT hc.card_id,
               hc.card_type_id,
               hc.label,
               EXISTS (
                   SELECT 1 FROM household_card_sections AS s
                   WHERE s.card_id = hc.card_id AND s.section_fingerprint = %s
               ),
               EXISTS (
                   SELECT 1 FROM household_card_sections AS s WHERE s.card_id = hc.card_id
               ),
               EXISTS (
                   SELECT 1
                   FROM household_card_members AS m
                   JOIN user_credit_cards AS ucc
                     ON ucc.user_id = m.user_id AND ucc.card_type_id = m.card_type_id
                    AND ucc.account_id = m.account_id
                   JOIN users AS u ON u.user_id = m.user_id
                   WHERE m.card_id = hc.card_id
                     AND m.card_type_id = hc.card_type_id
                     AND m.user_id = %s
                     AND ucc.active
                     -- 別のグループの利用者を結んだ対応は使わない。利用者のグループは
                     -- 外部キーで張れないので、ここで合わせる。
                     AND u.group_id = hc.group_id
               )
        FROM household_cards AS hc
        WHERE hc.group_id = %s
          AND hc.card_type_id = %s
          AND hc.active
        """,
        (fingerprint, access.user_id, access.group_id, CARD_TYPE_ID),
    )
    cards = cursor.fetchall()
    with_fingerprint = [card for card in cards if card[3]]
    incomplete = any(not card[4] for card in cards)
    if len(with_fingerprint) == 1 and not incomplete:
        chosen = with_fingerprint
    else:
        chosen = [card for card in with_fingerprint if card[5]]
    if len(chosen) != 1:
        raise CardNotRegisteredError(fingerprint)
    card_id, card_type_id, label = chosen[0][:3]
    return ResolvedCard(card_id=card_id, card_type_id=card_type_id, label=label)


def sole_statement_card(connection, *, access: AccessContext) -> ResolvedCard:


    cursor = connection.cursor()
    cursor.execute(
        "SELECT card_id, card_type_id, label FROM household_cards "
        "WHERE group_id = %s AND card_type_id = %s AND active ORDER BY card_id LIMIT 2",
        (access.group_id, CARD_TYPE_ID),
    )
    cards = cursor.fetchall()
    if len(cards) != 1:
        raise CardNotRegisteredError("")
    card_id, card_type_id, label = cards[0]
    return ResolvedCard(card_id=card_id, card_type_id=card_type_id, label=label)


def card_by_id(connection, *, access: AccessContext, card_id: str) -> ResolvedCard | None:


    cursor = connection.cursor()
    cursor.execute(
        "SELECT card_id, card_type_id, label FROM household_cards "
        "WHERE card_id = %s AND group_id = %s AND active",
        (card_id, access.group_id),
    )
    row = cursor.fetchone()
    return ResolvedCard(card_id=row[0], card_type_id=row[1], label=row[2]) if row else None


def card_for_new_rows(connection, *, access: AccessContext) -> str | None:


    cursor = connection.cursor()
    cursor.execute(
        """
        SELECT min(hc.card_id), count(*) = count(hc.card_id) AND count(DISTINCT hc.card_id) = 1
        FROM user_credit_cards AS ucc
        JOIN users AS u ON u.user_id = ucc.user_id
        LEFT JOIN household_card_members AS m
          ON m.user_id = ucc.user_id AND m.card_type_id = ucc.card_type_id AND m.account_id = ucc.account_id
        LEFT JOIN household_cards AS hc
          ON hc.card_id = m.card_id AND hc.card_type_id = m.card_type_id
         AND hc.group_id = u.group_id AND hc.active
        WHERE ucc.card_type_id = %s AND ucc.active AND u.group_id = %s
        """,
        (CARD_TYPE_ID, access.group_id),
    )
    card_id, sole = cursor.fetchone()
    return card_id if sole else None


def _visibility_sql(access: AccessContext, params: dict) -> tuple[str, str]:


    params["viewer"] = access.user_id
    params["viewer_group"] = access.group_id
    own = access_predicate(
        user="%(viewer)s",
        group="%(viewer_group)s",
        table="td",
        include_shared=access.display.show_shared,
    )


    partner_scopes = [access.to_partner_scope(user_id) for user_id in sorted(access.readable_personal_user_ids)]
    if not partner_scopes:
        return own, own
    params["readable"] = [scope.personal_user_id for scope in partner_scopes]
    granted = access_predicate(
        user="%(readable)s",
        group="%(viewer_group)s",
        table="td",
        include_shared=any(scope.include_shared for scope in partner_scopes),
        many_users=True,
    )
    return f"({own} OR {granted})", own


_SELECT = """
SELECT td.id,
       td.transaction_id,
       td.usage_date,
       td.amount,
       td.merchant,
       td.category,
       td.scope,
       COALESCE(td.is_edited, FALSE),
       td.advance_group_id,
       td.source,
       td.origin_card_id,
       td.origin_usage_day,
       td.origin_signed_amount,
       td.origin_currency,
       td.merchant_override,
       td.adopted_statement_line_id IS NOT NULL,
       -- 出自の表示にだけ使う。キーには使わない。
       ct.source,
       EXISTS (
           SELECT 1 FROM transaction_line_items AS li
           WHERE li.transaction_id = td.transaction_id AND li.group_id = td.group_id
       ),
       EXISTS (
           SELECT 1 FROM receipts AS r
           WHERE r.transaction_id = td.transaction_id AND r.group_id = td.group_id
       ),
       -- 別の請求書に、有効な所属がある。確報済みの他の請求月の明細を、この月の候補にしない。
       EXISTS (
           SELECT 1
           FROM nl_statement_memberships AS m
           JOIN nl_statements AS s ON s.id = m.statement_id AND s.group_id = m.group_id
           WHERE m.detail_id = td.id AND m.group_id = td.group_id AND m.released_at IS NULL
             AND NOT (s.card_id = %(card_id)s AND s.currency = %(currency)s
                      AND s.payment_month = %(payment_month)s)
       ),
       {visible},
       {writable}
FROM transaction_details AS td
LEFT JOIN canonical_transactions AS ct ON ct.id = td.adopted_canonical_id AND ct.group_id = td.group_id
WHERE {household}
  AND COALESCE(td.deleted, FALSE) = FALSE
  -- カード種別の壁。書き手が刻んだ種別で見る。種別が空で NL のラベルを持つ行は、刻印の前に入った
  -- 行である。落とすと、その買い物の CSV の行が「新規」になるので、読んで保留にする。
  AND (td.origin_card_type_id = %(card_type)s
       OR (td.origin_card_type_id IS NULL AND td.source = ANY(%(labels)s)))
  AND {reach}
ORDER BY td.id
LIMIT %(limit)s
{lock}
"""


_ROW_LOCK = "FOR UPDATE OF td"


_WINDOW_REACH = """(
        COALESCE(td.origin_usage_day, td.usage_date::date) >= %(window_from)s
    AND COALESCE(td.origin_usage_day, td.usage_date::date) < %(window_to)s
  )"""

_ID_REACH = "td.id = ANY(%(ids)s)"


def _origin(*, adopts_statement_line: bool, original_source: str | None, display_source: str | None) -> str:
    if adopts_statement_line:
        return "statement"
    source = original_source or display_source or ""
    if source.startswith("mail_"):
        return "gmail"
    if source.endswith("_csv_v1"):
        return "statement"
    return "unknown"


def _classify(
    rows: Iterable[Sequence],
    *,
    card: ResolvedCard,
    currency: str,
    show_shared: bool,
) -> tuple[list[Member], dict[str, int], list[int]]:
    members: list[Member] = []
    excluded = {kind: 0 for kind in EXCLUDED_KINDS}
    excluded_ids: list[int] = []

    for (
        detail_id, transaction_id, usage_date, amount, merchant, category, scope, is_edited,
        advance_group_id, display_source, origin_card_id, origin_usage_day, origin_signed_amount,
        origin_currency, merchant_override, adopts_statement_line, original_source,
        has_line_items, has_receipt, in_other_statement, visible, writable,
    ) in rows:
        if visible:
            visibility = VISIBLE
        elif scope == "shared" and not show_shared:


            visibility = SHARED_NOT_SHOWN
        else:
            visibility = HIDDEN


        if advance_group_id:
            left_out = "advance"
        elif (transaction_id or "").startswith("manual-"):
            left_out = "manual"
        elif origin_currency is not None and origin_currency != currency:
            left_out = "other_currency"
        elif origin_card_id is not None and origin_card_id != card.card_id:
            left_out = "other_card"
        elif in_other_statement:
            left_out = "other_statement"
        else:
            left_out = None
        if left_out:
            excluded_ids.append(int(detail_id))
            if visibility == VISIBLE:
                excluded[left_out] += 1
            continue
        hold = None if origin_card_id is not None else HOLD_CARD_UNRESOLVED

        if origin_usage_day is not None:

            usage_day = origin_usage_day
            signed_amount = int(origin_signed_amount)
        else:

            usage_day = usage_date.date()
            signed_amount = int(amount)
            hold = hold or HOLD_ORIGINAL_UNKNOWN


        dependents = tuple(
            name
            for name, present in ((DEPENDENT_LINE_ITEMS, has_line_items), (DEPENDENT_RECEIPT, has_receipt))
            if present and writable
        )
        members.append(
            Member(
                detail_id=int(detail_id),
                usage_day=usage_day,
                signed_amount=signed_amount,
                origin=_origin(
                    adopts_statement_line=bool(adopts_statement_line),
                    original_source=original_source,
                    display_source=display_source,
                ),
                visibility=visibility,
                writable=bool(writable) and visibility == VISIBLE,
                hold=hold,
                display=(
                    Display(
                        usage_date=usage_date,
                        amount=int(amount),
                        merchant=merchant,
                        category=category,
                        scope=scope,
                        is_edited=bool(is_edited),
                        merchant_overwritable=merchant_override == MERCHANT_AS_ORIGINAL,
                        dependents=dependents,
                    )
                    if visibility == VISIBLE
                    else None
                ),
            )
        )
    return members, excluded, excluded_ids


def _read(
    connection,
    *,
    access: AccessContext,
    card: ResolvedCard,
    source_labels: Sequence[str],
    currency: str,
    payment_month: date,
    household: str,
    reach: str,
    params: dict,
    limit: int,
    lock_rows: bool = False,
) -> Population:


    cursor = connection.cursor()
    params = dict(params)
    visible, writable = _visibility_sql(access, params)
    params.update(
        household_group=access.group_id,
        card_type=card.card_type_id,
        card_id=card.card_id,
        currency=currency,
        payment_month=payment_month,
        labels=list(source_labels),
        limit=limit + 1,
    )
    cursor.execute(
        _SELECT.format(
            visible=visible, writable=writable, household=household, reach=reach,
            lock=_ROW_LOCK if lock_rows else "",
        ),
        params,
    )
    rows = cursor.fetchall()
    members, excluded, excluded_ids = _classify(
        rows[:limit],
        card=card,
        currency=currency,
        show_shared=access.display.show_shared,
    )
    return Population(
        members=tuple(members),
        excluded=excluded,
        excluded_ids=tuple(excluded_ids),
        truncated=len(rows) > limit,
    )


def read_population(
    connection,
    *,
    access: AccessContext,
    card: ResolvedCard,
    source_labels: Sequence[str],
    currency: str,
    payment_month: date,
    window: tuple[date, date],
    lock_rows: bool = False,
) -> Population:


    window_from, window_to = window
    return _read(
        connection,
        access=access,
        card=card,
        source_labels=source_labels,
        currency=currency,
        payment_month=payment_month,
        household=household_row_predicate(group="%(household_group)s", table="td"),
        reach=_WINDOW_REACH,
        params={"window_from": window_from, "window_to": window_to},
        limit=POPULATION_CAP,
        lock_rows=lock_rows,
    )


def read_members_by_id(
    connection,
    *,
    access: AccessContext,
    card: ResolvedCard,
    source_labels: Sequence[str],
    currency: str,
    payment_month: date,
    detail_ids: Sequence[int],
) -> Population:


    if not detail_ids:
        return Population(members=(), excluded={kind: 0 for kind in EXCLUDED_KINDS}, excluded_ids=(), truncated=False)
    return _read(
        connection,
        access=access,
        card=card,
        source_labels=source_labels,
        currency=currency,
        payment_month=payment_month,
        household=household_row_predicate(group="%(household_group)s", table="td"),
        reach=_ID_REACH,
        params={"ids": list(detail_ids)},
        limit=len(detail_ids),
    )


@dataclass(frozen=True)
class RowState:


    deleted: bool
    visibility: str
    key: tuple[date, int]

    writable: bool


def read_row_states(connection, *, access: AccessContext, detail_ids: Sequence[int]) -> dict[int, RowState]:


    if not detail_ids:
        return {}
    params: dict = {"household_group": access.group_id, "ids": [int(detail_id) for detail_id in detail_ids]}
    visible, writable = _visibility_sql(access, params)
    cursor = connection.cursor()
    cursor.execute(
        f"""
        SELECT td.id, COALESCE(td.deleted, FALSE), td.scope, {visible}, {writable},
               COALESCE(td.origin_usage_day, td.usage_date::date),
               COALESCE(td.origin_signed_amount, td.amount)
        FROM transaction_details AS td
        WHERE {household_row_predicate(group="%(household_group)s", table="td")}
          AND td.id = ANY(%(ids)s)
        """,
        params,
    )
    states = {}
    for detail_id, deleted, scope, seen, written, key_day, key_amount in cursor.fetchall():
        if seen:
            visibility = VISIBLE
        elif scope == "shared" and not access.display.show_shared:
            visibility = SHARED_NOT_SHOWN
        else:
            visibility = HIDDEN
        states[int(detail_id)] = RowState(
            deleted=bool(deleted), visibility=visibility, key=(key_day, int(key_amount)), writable=bool(written)
        )
    return states


def transaction_ids_of(connection, *, access: AccessContext, detail_ids: Sequence[int]) -> dict[int, str]:


    wanted = sorted({int(detail_id) for detail_id in detail_ids})
    if not wanted:
        return {}
    params: dict = {"household_group": access.group_id, "ids": wanted}
    _, writable = _visibility_sql(access, params)
    cursor = connection.cursor()
    cursor.execute(
        f"""
        SELECT td.id, td.transaction_id
        FROM transaction_details AS td
        WHERE {household_row_predicate(group="%(household_group)s", table="td")}
          AND td.id = ANY(%(ids)s)
          AND {writable}
        """,
        params,
    )
    return {int(detail_id): transaction_id for detail_id, transaction_id in cursor.fetchall() if transaction_id}


def created_rows_stand(connection, *, access: AccessContext, detail_ids: Sequence[int], card_id: str) -> bool:


    wanted = sorted({int(detail_id) for detail_id in detail_ids})
    if not wanted:
        return True
    params: dict = {"household_group": access.group_id, "ids": wanted, "card_id": card_id}
    visible, _ = _visibility_sql(access, params)
    cursor = connection.cursor()
    cursor.execute(
        f"""
        SELECT count(*)
        FROM transaction_details AS td
        WHERE {household_row_predicate(group="%(household_group)s", table="td")}
          AND td.id = ANY(%(ids)s)
          AND COALESCE(td.deleted, FALSE) = FALSE
          AND td.origin_card_id = %(card_id)s
          AND td.adopted_statement_line_id IS NOT NULL
          AND td.origin_usage_day IS NOT NULL
          AND {visible}
        """,
        params,
    )
    return int(cursor.fetchone()[0]) == len(wanted)


@dataclass(frozen=True)
class AdditionConflicts:


    hidden: bool
    existing_lines: frozenset[int]


_ADDITION_CANDIDATE = """
{household}
  AND COALESCE(td.deleted, FALSE) = FALSE
  AND (td.origin_card_type_id = %(card_type)s
       OR (td.origin_card_type_id IS NULL AND td.source = ANY(%(labels)s)))
  AND (date_trunc('month', COALESCE(td.origin_usage_day, td.usage_date::date))::date = ANY(%(months)s::date[])
       OR date_trunc('month', td.usage_date::date)::date = ANY(%(months)s::date[]))
"""


def read_addition_conflicts(
    connection, *, access: AccessContext, labels: Sequence[str], rows: Sequence[tuple[int, date, int, str]]
) -> AdditionConflicts:


    if not rows:
        return AdditionConflicts(hidden=False, existing_lines=frozenset())
    params: dict = {
        "household_group": access.group_id,
        "card_type": CARD_TYPE_ID,
        "labels": list(labels),
        "months": sorted({day.replace(day=1) for _, day, _, _ in rows}),
    }
    visible, _ = _visibility_sql(access, params)
    candidate = _ADDITION_CANDIDATE.format(household=household_row_predicate(group="%(household_group)s", table="td"))
    cursor = connection.cursor()
    cursor.execute(
        f"""
        SELECT EXISTS (
            SELECT 1 FROM transaction_details AS td
            WHERE {candidate}
              AND NOT COALESCE({visible}, FALSE)
        )
        """,
        params,
    )
    if cursor.fetchone()[0]:
        return AdditionConflicts(hidden=True, existing_lines=frozenset())
    params["lines"] = [int(line) for line, _, _, _ in rows]
    params["days"] = [day for _, day, _, _ in rows]
    params["amounts"] = [int(amount) for _, _, amount, _ in rows]
    params["merchants"] = [merchant for _, _, _, merchant in rows]
    cursor.execute(
        f"""
        WITH wanted AS (
            SELECT f.line, f.day, f.amount, btrim(normalize(f.merchant, NFKC)) AS merchant_key
            FROM unnest(%(lines)s::int[], %(days)s::date[], %(amounts)s::bigint[], %(merchants)s::text[])
                 AS f(line, day, amount, merchant)
        ), candidates AS MATERIALIZED (
            SELECT td.usage_date::date AS shown_day, td.amount::bigint AS shown_amount,
                   td.origin_usage_day, td.origin_signed_amount::bigint AS origin_amount,
                   btrim(normalize(td.merchant, NFKC)) AS merchant_key
            FROM transaction_details AS td
            WHERE {candidate}
              AND {visible}
        )
        SELECT DISTINCT w.line
        FROM wanted AS w
        JOIN candidates AS c ON c.merchant_key = w.merchant_key
         AND ((c.shown_day = w.day AND c.shown_amount = w.amount)
              OR (c.origin_usage_day = w.day AND c.origin_amount = w.amount))
        """,
        params,
    )
    return AdditionConflicts(hidden=False, existing_lines=frozenset(int(line) for (line,) in cursor.fetchall()))


@dataclass(frozen=True)
class NamedRow:


    deleted: bool
    mine: bool
    visible: bool
    usage_day: date | None
    signed_amount: int | None
    merchant: str | None


def read_rows_named(connection, *, access: AccessContext, transaction_ids: Sequence[str]) -> dict[str, NamedRow]:


    wanted = sorted({str(transaction_id) for transaction_id in transaction_ids})
    if not wanted:
        return {}
    params: dict = {"household_group": access.group_id, "ids": wanted}
    visible, _ = _visibility_sql(access, params)
    cursor = connection.cursor()
    cursor.execute(
        f"""
        SELECT named.transaction_id, named.deleted, named.mine, named.visible,
               CASE WHEN named.mine THEN named.origin_usage_day END,
               CASE WHEN named.mine THEN named.origin_signed_amount END,
               CASE WHEN named.mine THEN named.merchant END
        FROM (
            SELECT td.transaction_id,
                   COALESCE(td.deleted, FALSE) AS deleted,
                   COALESCE(td.scope = 'personal' AND td.personal_user_id = %(viewer)s, FALSE) AS mine,
                   COALESCE({visible}, FALSE) AS visible,
                   td.origin_usage_day, td.origin_signed_amount, td.merchant
            FROM transaction_details AS td
            WHERE {household_row_predicate(group="%(household_group)s", table="td")}
              AND td.transaction_id = ANY(%(ids)s)
        ) AS named
        """,
        params,
    )
    return {
        transaction_id: NamedRow(
            deleted=bool(deleted),
            mine=bool(mine),
            visible=bool(seen),
            usage_day=usage_day,
            signed_amount=None if signed_amount is None else int(signed_amount),
            merchant=merchant,
        )
        for transaction_id, deleted, mine, seen, usage_day, signed_amount, merchant in cursor.fetchall()
    }


def added_rows_stand(connection, *, access: AccessContext, detail_ids: Sequence[int], card_id: str) -> bool:


    wanted = sorted({int(detail_id) for detail_id in detail_ids})
    if not wanted:
        return True
    params: dict = {"household_group": access.group_id, "ids": wanted, "card_id": card_id, "card_type": CARD_TYPE_ID}
    visible, _ = _visibility_sql(access, params)
    cursor = connection.cursor()
    cursor.execute(
        f"""
        SELECT count(*)
        FROM transaction_details AS td
        WHERE {household_row_predicate(group="%(household_group)s", table="td")}
          AND td.id = ANY(%(ids)s)
          AND COALESCE(td.deleted, FALSE) = FALSE
          AND td.origin_card_type_id = %(card_type)s
          AND td.origin_card_id = %(card_id)s
          AND td.origin_usage_day IS NOT NULL
          AND td.origin_signed_amount IS NOT NULL
          AND {visible}
        """,
        params,
    )
    return int(cursor.fetchone()[0]) == len(wanted)


def digest(members: Iterable[Member], saved: Iterable, deleted: Iterable[int]) -> str:


    deleted = frozenset(deleted)
    lines = sorted(
        f"{member.detail_id}|{member.usage_day.isoformat()}|{member.signed_amount}|{member.hold or ''}"
        for member in members
    )
    lines += sorted(
        "S|{}|{}|{}|{}|{}|{}|{}".format(
            link.detail_id,
            link.basis,
            link.usage_day.isoformat() if link.usage_day else "",
            "" if link.signed_amount is None else link.signed_amount,
            link.merchant or "",
            "" if link.occurrence is None else link.occurrence,
            int(link.detail_id in deleted),
        )
        for link in saved
    )
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()
