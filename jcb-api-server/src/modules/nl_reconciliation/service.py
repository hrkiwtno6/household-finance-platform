

from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import json
import re
import secrets
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable, Sequence

import psycopg2

from src.domain.calendar_months import month_text, shift_month
from src.infrastructure import origin_stamp
from src.infrastructure.postgres import postgres_connection
from src.modules.nl_reconciliation import matcher, plan_store, population, saved, statement_store
from src.modules.nl_reconciliation.schemas import MAX_CHANGES_PER_PATCH, PlanChange, PlanView
from src.modules.nl_reconciliation.population import (
    HIDDEN,
    SHARED_NOT_SHOWN,
    VISIBLE,
    CardNotRegisteredError,
    Member,
    ResolvedCard,
)
from src.modules.nl_statement.parser import LAYOUT_UNCONFIRMED, UNCONFIRMED_PARSER_VERSION
from src.modules.nl_statement.service import ValidatedRow, validate_statement
from src.modules.nl_statement.store import PARSER_VERSION
from src.modules.payment_flow.card_index import SourceCardIndex
from src.modules.payment_flow.repository import load_payment_statuses, payment_card_configs
from src.modules.payment_flow.schedule_service import billing_range
from src.security.models import AccessContext

__all__ = [
    "CardConfigurationError",
    "CardNotRegisteredError",
    "ChangeNotAcceptedError",
    "ComparisonFailedError",
    "ComparisonInProgressError",
    "DeclaredPaymentMonthError",
    "OpenPeriodError",
    "PaymentMonthError",
    "PlanNotUsableError",
    "PreviewVersionConflictError",
    "StatementNotComparableError",
    "StatementTooLargeError",
    "TooManyComparisonsError",
    "TooManyPatchesError",
    "change_plan",
    "compare",
    "read_plan",
]

PLAN_LIFETIME = timedelta(minutes=30)


STATEMENT_CURRENCY = "JPY"


MAX_MONTHS_BACK = 24


PAYMENT_MONTH_SEARCH = 4


MAX_COMPARISONS_PER_HOUR = 20
MAX_LINES_PER_COMPARISON = 1000
MAX_LINES_PER_HOUR = 5000
MAX_LINES_PER_DAY = 10000


MAX_PATCHES_PER_PLAN = 200


MAX_DECISIONS_BYTES = 1024 * 1024

REASON_OWNER = "owner_confirmation_required"
REASON_SHARED = "shared_ledger_not_shown"
REASON_NEAR = "near_candidate"


REASON_CROWDED = "too_many_near_candidates"

_NEAR_DAY_DIFFS = tuple(diff for diff in range(-matcher.NEAR_DAYS, matcher.NEAR_DAYS + 1) if diff)


BLOCKED_UNRESOLVED = "unresolved_groups"
BLOCKED_OTHER_MEMBERS = "other_members_rows"
BLOCKED_SHARED = "shared_ledger_not_shown"
BLOCKED_TARGET = "target_not_confirmed"


BLOCKED_PAID = "payment_month_paid"

BLOCKED_ORIGINS = "origin_mismatch"


BLOCKED_NO_MATCH = "statement_matches_nothing"


MIN_MATCHED_PERCENT = 50


KNOWN_PARSER_VERSIONS = frozenset({PARSER_VERSION, UNCONFIRMED_PARSER_VERSION})

_LIVE_KEY = "nl_reconciliation_plans_live_key"

_STAGE_REUSE = "reuse"
_REFUSAL = "this reconciliation plan can no longer be used"

REFUSAL = _REFUSAL


_PLAN_ID = re.compile(r"nlrp_[A-Za-z0-9_-]{8,64}")


class StatementNotComparableError(ValueError):


    code = "statement_rows_invalid"

    def __init__(self, message: str, *, line: int | None = None, column: str | None = None) -> None:
        super().__init__(message)
        self.line = line
        self.column = column


class StatementTooLargeError(ValueError):
    pass


class PaymentMonthError(ValueError):
    pass


class DeclaredPaymentMonthError(ValueError):
    pass


class OpenPeriodError(ValueError):
    pass


class PlanNotUsableError(PermissionError):
    pass


class PreviewVersionConflictError(RuntimeError):
    pass


class ChangeNotAcceptedError(ValueError):
    pass


class TooManyPatchesError(RuntimeError):
    pass


class TooManyComparisonsError(RuntimeError):
    pass


class ComparisonInProgressError(RuntimeError):
    pass


class ComparisonFailedError(RuntimeError):


    def __init__(self, stage: str, *, sqlstate: str | None, constraint: str | None) -> None:
        super().__init__(f"the comparison failed at {stage}")
        self.stage = stage
        self.sqlstate = sqlstate
        self.constraint = constraint


class CardConfigurationError(RuntimeError):
    pass


def _plan_id() -> str:
    return f"nlrp_{secrets.token_urlsafe(18)}"


def is_plan_id(plan_id: str) -> bool:
    return bool(_PLAN_ID.fullmatch(plan_id))


def _derived(secret: str, prefix: str, key: str) -> str:


    digest = hmac.new(secret.encode("ascii"), key.encode("utf-8"), hashlib.sha256).digest()
    return prefix + base64.urlsafe_b64encode(digest).decode("ascii")[:22]


def _pair_key(line: int, detail_id: int) -> str:
    return f"P:{line}:{detail_id}"


def _create_key(line: int) -> str:
    return f"C:{line}"


def _delete_key(detail_id: int) -> str:
    return f"D:{detail_id}"


def _card_config(card_index: SourceCardIndex) -> dict:

    for config in payment_card_configs(card_index):
        if config.get("card_id") == population.CARD_TYPE_ID:
            return config
    raise CardConfigurationError("the NL card definition is missing")


def _database_failure(stage: str, exc: psycopg2.Error) -> Exception:
    constraint = getattr(getattr(exc, "diag", None), "constraint_name", None)
    if isinstance(exc, psycopg2.errors.UniqueViolation) and constraint == _LIVE_KEY:
        return ComparisonInProgressError("another comparison is already in progress")
    if stage == _STAGE_REUSE and isinstance(exc, psycopg2.errors.LockNotAvailable):


        return ComparisonInProgressError("another comparison is already in progress")
    return ComparisonFailedError(stage, sqlstate=getattr(exc, "pgcode", None), constraint=constraint)


def _stored_matching(
    matching: matcher.Matching,
    *,
    excluded_ids: Sequence[int],
    resolution: saved.Resolution,
    unseen_links: Sequence[int],
    phantoms: Sequence[saved.Phantom],
) -> dict:


    return {
        "secret": secrets.token_urlsafe(32),
        "groups": [
            {"lines": list(group.lines), "existing": list(group.existing)} for group in matching.groups
        ],
        "near": [[candidate.line, candidate.existing] for candidate in matching.near],


        "crowded_lines": sorted(matching.crowded_lines),
        "excluded_ids": list(excluded_ids),
        "fixed": [[line_ref, detail_id, basis] for line_ref, detail_id, basis in resolution.fixed],
        "skipped": [[line_ref, reason, detail_id] for line_ref, reason, detail_id in resolution.skipped],
        "kept": sorted(resolution.kept),
        "unseen_links": sorted(int(detail_id) for detail_id in unseen_links),
        "phantoms": sorted(phantom.detail_id for phantom in phantoms),
    }


def _statement_window(rows: Sequence[ValidatedRow], config: dict) -> tuple[date, date, date]:


    first = min(row.usage_date for row in rows)
    last = max(row.usage_date for row in rows)
    first_month = date(first.year, first.month, 1)
    for shift in range(PAYMENT_MONTH_SEARCH):
        payment_month = shift_month(first_month, shift)
        if payment_month is None:
            break
        try:
            window_from, window_to = billing_range(payment_month, config)
        except (ValueError, OverflowError):
            continue
        if window_from <= first and last < window_to:
            return payment_month, window_from, window_to
    raise PaymentMonthError("the statement month is out of range")


def _payment_month_of(day: date, config: dict) -> date | None:
    usage_month = date(day.year, day.month, 1)
    for shift in range(PAYMENT_MONTH_SEARCH):
        payment_month = shift_month(usage_month, shift)
        if payment_month is None:
            break
        try:
            window_from, window_to = billing_range(payment_month, config)
        except (ValueError, OverflowError):
            continue
        if window_from <= day < window_to:
            return payment_month
    return None


@dataclass(frozen=True)
class _Checks:

    config: dict

    paid_months: frozenset
    origin_mismatch: bool

    unseen_saved: dict


    unwritable_saved: bool

    new_rows_card: str | None


def paid_payment_months(connection, *, access: AccessContext) -> frozenset:
    prefix = f"{population.CARD_TYPE_ID}:"
    paid: set[date] = set()
    for item in load_payment_statuses(access.group_id, conn=connection):
        payment_id = str(item.get("payment_id") or "")
        if item.get("status") != "paid" or not payment_id.startswith(prefix):
            continue
        try:
            year, month = payment_id[len(prefix):].split("-")
            paid.add(date(int(year), int(month), 1))
        except ValueError:

            continue
    return frozenset(paid)


def _checks(
    connection, *, access: AccessContext, members: Sequence[Member], config: dict, states: dict
) -> _Checks:


    mismatch = bool(members) and all(
        member.visibility == VISIBLE and member.writable for member in members
    ) and bool(origin_stamp.origin_differences_of(connection.cursor(), [member.detail_id for member in members]))
    return _Checks(
        config=config,
        paid_months=paid_payment_months(connection, access=access),
        origin_mismatch=mismatch,
        unseen_saved={
            detail_id: state.visibility for detail_id, state in states.items() if state.visibility != VISIBLE
        },
        unwritable_saved=any(state.visibility == VISIBLE and not state.writable for state in states.values()),
        new_rows_card=population.card_for_new_rows(connection, access=access),
    )


def _saved(connection, *, access: AccessContext, card_id: str, currency: str, payment_month: date):
    links = statement_store.read_saved(
        connection.cursor(),
        group_id=access.group_id,
        card_id=card_id,
        currency=currency,
        payment_month=payment_month,
    )
    states = population.read_row_states(
        connection, access=access, detail_ids=sorted({link.detail_id for link in links})
    )
    return links, states


def _deleted(states: dict) -> list[int]:
    return [detail_id for detail_id, state in states.items() if state.deleted]


def _phantom_members(phantoms: Sequence[saved.Phantom], states: dict) -> list[Member]:


    return [
        Member(
            detail_id=phantom.detail_id,
            usage_day=phantom.usage_day,
            signed_amount=phantom.signed_amount,
            origin="unknown",
            visibility=states[phantom.detail_id].visibility,
            writable=False,
            hold=None,
            display=None,
        )
        for phantom in phantoms
    ]


@dataclass(frozen=True)
class _Window:

    read: population.Population
    links: tuple
    states: dict

    seen: tuple
    phantoms: tuple

    members: tuple
    digest: str


def _read_window(
    connection,
    *,
    access: AccessContext,
    card: ResolvedCard,
    config: dict,
    currency: str,
    payment_month: date,
    window: tuple[date, date],
    lock_rows: bool = False,
) -> _Window:
    read = population.read_population(
        connection,
        access=access,
        card=card,
        source_labels=config["source_labels"],
        currency=currency,
        payment_month=payment_month,
        window=window,
        lock_rows=lock_rows,
    )

    links, states = _saved(
        connection, access=access, card_id=card.card_id, currency=currency, payment_month=payment_month
    )
    seen = tuple(detail_id for detail_id, state in states.items() if state.visibility == VISIBLE)

    phantoms = saved.phantoms(
        links,
        [member.detail_id for member in read.members],
        visible=seen,
        keys={detail_id: state.key for detail_id, state in states.items()},
    )
    members = (*read.members, *_phantom_members(phantoms, states))
    return _Window(
        read=read,
        links=links,
        states=states,
        seen=seen,
        phantoms=phantoms,
        members=members,


        digest=population.digest(members, links, _deleted(states)),
    )


@dataclass(frozen=True)
class _Opened:


    stored: plan_store.StoredPlan
    read: population.Population
    card: ResolvedCard
    checks: _Checks
    members: tuple

    saved_ids: frozenset


def compare(
    content: bytes,
    *,
    access: AccessContext,
    card_index: SourceCardIndex,
    lifetime: timedelta = PLAN_LIFETIME,
) -> PlanView:


    outcome = validate_statement(content)
    if not outcome.ok:
        first = outcome.row_errors[0]
        raise StatementNotComparableError(
            "the statement has rows that cannot be registered", line=first.line, column=first.column
        )
    if len(outcome.rows) > MAX_LINES_PER_COMPARISON:
        raise StatementTooLargeError("the statement has more rows than a comparison accepts")

    config = _card_config(card_index)
    payment_month, window_from, window_to = _statement_window(outcome.rows, config)
    declared = outcome.format.declared_payment_month
    if declared is not None and declared != month_text(payment_month):
        raise DeclaredPaymentMonthError("the statement names another payment month than its rows")
    parser_version = (
        UNCONFIRMED_PARSER_VERSION if outcome.format.layout == LAYOUT_UNCONFIRMED else PARSER_VERSION
    )
    lines = [
        {
            "line": row.line,
            "usage_day": row.usage_date.isoformat(),
            "merchant": row.merchant,
            "amount": row.amount,
            "note": row.note,
        }
        for row in outcome.rows
    ]

    stage = "resolve"
    with postgres_connection() as connection:
        try:
            cursor = connection.cursor()
            if not plan_store.month_is_in_range(cursor, payment_month, months_back=MAX_MONTHS_BACK):
                raise PaymentMonthError("the statement month is out of range")
            if outcome.format.layout == LAYOUT_UNCONFIRMED and not plan_store.period_has_closed(
                cursor, window_to
            ):
                raise OpenPeriodError("the statement's period has not closed yet")
            card = population.resolve_statement_card(
                connection, access=access, card_info=outcome.format.card_info
            )


            _refuse_over_the_limits(cursor, asker_user_id=access.user_id, line_count=len(lines))

            stage = "population"
            window = _read_window(
                connection,
                access=access,
                card=card,
                config=config,
                currency=STATEMENT_CURRENCY,
                payment_month=payment_month,
                window=(window_from, window_to),
            )
            read, links, states = window.read, window.links, window.states
            seen, phantoms, members, digest = window.seen, window.phantoms, window.members, window.digest

            content_sha256 = hashlib.sha256(content).hexdigest()
            stage = _STAGE_REUSE
            reused = _reusable_plan(
                connection,
                access=access,
                card_index=card_index,
                card=card,
                content_sha256=content_sha256,
                parser_version=parser_version,
                digest=digest,
                truncated=read.truncated,
            )
            if reused is not None:


                _refuse_over_the_limits(cursor, asker_user_id=access.user_id, line_count=0)
                plan_store.record_comparison(
                    cursor,
                    asker_user_id=access.user_id,
                    group_id=access.group_id,
                    card_id=card.card_id,
                    payment_month=payment_month,
                    line_count=0,
                )
                view = _render(
                    reused.stored,
                    reused.members,
                    reused.read.excluded,
                    reused.card,
                    shared_drawn=access.display.show_shared,
                    checks=reused.checks,
                )
                connection.commit()
                return view

            stage = "match"

            resolution = saved.resolve(
                [
                    saved.StatementLine(
                        ref=row.line, usage_day=row.usage_date, signed_amount=row.amount, merchant=row.merchant
                    )
                    for row in outcome.rows
                ],
                links,
                [member.detail_id for member in read.members],

                visible=seen,
                deleted=_deleted(states),
            )
            free_lines = set(resolution.free_lines)
            matching = matcher.match(
                [
                    matcher.Line(ref=row.line, usage_day=row.usage_date, signed_amount=row.amount)
                    for row in outcome.rows
                    if row.line in free_lines
                ],
                [
                    matcher.Existing(
                        ref=member.detail_id, usage_day=member.usage_day, signed_amount=member.signed_amount
                    )
                    for member in read.members
                    if member.detail_id in resolution.free_details
                ]
                + [
                    matcher.Existing(
                        ref=phantom.detail_id, usage_day=phantom.usage_day, signed_amount=phantom.signed_amount
                    )
                    for phantom in phantoms
                ],
            )

            stage = "save"
            plan_store.drop_expired(cursor)
            plan_store.drop_for_asker(cursor, asker_user_id=access.user_id)
            plan_id = _plan_id()
            plan_store.insert(
                cursor,
                plan_id=plan_id,
                asker_user_id=access.user_id,
                group_id=access.group_id,
                card_id=card.card_id,
                currency=STATEMENT_CURRENCY,
                payment_month=payment_month,
                content_sha256=content_sha256,
                parser_version=parser_version,
                rule_version=matcher.RULE_VERSION,
                window_from=window_from,
                window_to_exclusive=window_to,
                lines=lines,
                matching=_stored_matching(
                    matching,
                    excluded_ids=read.excluded_ids,
                    resolution=resolution,
                    unseen_links=[
                        detail_id for detail_id, state in states.items() if state.visibility != VISIBLE
                    ],
                    phantoms=phantoms,
                ),
                population_digest=digest,
                blocked_reasons=["population_truncated"] if read.truncated else [],
                lifetime=lifetime,
            )


            _refuse_over_the_limits(cursor, asker_user_id=access.user_id, line_count=len(lines))
            plan_store.record_comparison(
                cursor,
                asker_user_id=access.user_id,
                group_id=access.group_id,
                card_id=card.card_id,
                payment_month=payment_month,
                line_count=len(lines),
            )
            stored = plan_store.read(cursor, plan_id)
            view = _render(
                stored,
                members,
                read.excluded,
                card,
                shared_drawn=access.display.show_shared,

                checks=_checks(connection, access=access, members=members, config=config, states=states),
            )
            connection.commit()
        except psycopg2.Error as exc:


            raise _database_failure(stage, exc) from None
    return view


def _refuse_over_the_limits(cursor, *, asker_user_id: str, line_count: int) -> None:
    recent, lines_in_the_hour, lines_in_the_day = plan_store.recent_comparisons(
        cursor, asker_user_id=asker_user_id
    )
    if (
        recent >= MAX_COMPARISONS_PER_HOUR
        or lines_in_the_hour + line_count > MAX_LINES_PER_HOUR
        or lines_in_the_day + line_count > MAX_LINES_PER_DAY
    ):
        raise TooManyComparisonsError("too many comparisons")


def _open(
    connection, plan_id: str, *, access: AccessContext, card_index: SourceCardIndex, whole_window: bool = False
) -> _Opened:


    cursor = connection.cursor()
    stored = plan_store.read(cursor, plan_id)
    if (
        stored is None
        or stored.asker_user_id != access.user_id
        or stored.group_id != access.group_id
        or not stored.live


        or stored.rule_version != matcher.RULE_VERSION
        or stored.parser_version not in KNOWN_PARSER_VERSIONS
    ):
        raise PlanNotUsableError(_REFUSAL)
    card = population.card_by_id(connection, access=access, card_id=stored.card_id)
    if card is None:
        raise PlanNotUsableError(_REFUSAL)
    if stored.parser_version == UNCONFIRMED_PARSER_VERSION:


        try:
            sole = population.sole_statement_card(connection, access=access)
        except CardNotRegisteredError:
            raise PlanNotUsableError(_REFUSAL) from None
        if sole.card_id != card.card_id:
            raise PlanNotUsableError(_REFUSAL)


    phantom_ids = {int(detail_id) for detail_id in stored.matching.get("phantoms", [])}
    detail_ids = sorted(
        (
            {int(detail_id) for group in stored.matching["groups"] for detail_id in group["existing"]}
            | {int(detail_id) for _, detail_id, _ in stored.matching.get("fixed", [])}
        )
        - phantom_ids
    )
    excluded_ids = [int(detail_id) for detail_id in stored.matching.get("excluded_ids", [])]
    config = _card_config(card_index)
    if whole_window:
        _refuse_a_changed_window(connection, stored, card, config, access=access, lock_rows=True)
    read = population.read_members_by_id(
        connection,
        access=access,
        card=card,
        source_labels=config["source_labels"],
        currency=stored.currency,
        payment_month=stored.payment_month,
        detail_ids=detail_ids + excluded_ids,
    )
    links, states = _saved(
        connection, access=access, card_id=stored.card_id, currency=stored.currency,
        payment_month=stored.payment_month,
    )


    seen_since = any(
        states[detail_id].visibility == VISIBLE
        for detail_id in (int(item) for item in stored.matching.get("unseen_links", []))
        if detail_id in states
    )

    if not phantom_ids <= set(states):
        raise PlanNotUsableError(_REFUSAL)


    members = (
        *read.members,
        *_phantom_members(
            [saved.Phantom(detail_id, *states[detail_id].key) for detail_id in sorted(phantom_ids)], states
        ),
    )
    if (
        len(read.members) != len(detail_ids)
        or population.digest(members, links, _deleted(states)) != stored.population_digest
        or seen_since
    ):
        raise PlanNotUsableError(_REFUSAL)
    return _Opened(
        stored=stored,
        read=read,
        card=card,

        checks=_checks(connection, access=access, members=members, config=config, states=states),
        members=members,
        saved_ids=frozenset(
            detail_id for detail_id, state in states.items() if state.visibility == VISIBLE and state.writable
        ),
    )


def _refuse_a_changed_window(
    connection, stored: plan_store.StoredPlan, card: ResolvedCard, config: dict, *, access: AccessContext,
    lock_rows: bool,
) -> None:
    window = _read_window(
        connection,
        access=access,
        card=card,
        config=config,
        currency=stored.currency,
        payment_month=stored.payment_month,
        window=(stored.window_from, stored.window_to_exclusive),
        lock_rows=lock_rows,
    )
    if (
        window.digest != stored.population_digest
        or window.read.truncated != ("population_truncated" in stored.blocked_reasons)
    ):
        raise PlanNotUsableError(_REFUSAL)


def refuse_a_changed_window(connection, opened: _Opened, *, access: AccessContext) -> None:
    _refuse_a_changed_window(connection, opened.stored, opened.card, opened.checks.config, access=access, lock_rows=False)


def open_plan(
    connection, plan_id: str, *, access: AccessContext, card_index: SourceCardIndex, whole_window: bool = False
) -> _Opened:
    return _open(connection, plan_id, access=access, card_index=card_index, whole_window=whole_window)


def draw_plan(opened: _Opened, *, access: AccessContext) -> "_Drawing":
    return _draw(
        opened.stored,
        opened.members,
        opened.read.excluded,
        opened.card,
        shared_drawn=access.display.show_shared,
        checks=opened.checks,
    )


def read_plan(plan_id: str, *, access: AccessContext, card_index: SourceCardIndex) -> PlanView:
    if not _PLAN_ID.fullmatch(plan_id):
        raise PlanNotUsableError(_REFUSAL)
    with postgres_connection() as connection:
        try:
            opened = _open(connection, plan_id, access=access, card_index=card_index)
            return _render(
                opened.stored,
                opened.members,
                opened.read.excluded,
                opened.card,
                shared_drawn=access.display.show_shared,
                checks=opened.checks,
            )
        except psycopg2.Error as exc:
            raise _database_failure("read", exc) from None


def change_plan(plan_id: str, change: PlanChange, *, access: AccessContext, card_index: SourceCardIndex) -> PlanView:


    if not _PLAN_ID.fullmatch(plan_id):
        raise PlanNotUsableError(_REFUSAL)
    with postgres_connection() as connection:
        try:
            opened = _open(connection, plan_id, access=access, card_index=card_index)
            stored, read, card = opened.stored, opened.read, opened.card
            _refuse_a_stale_change(stored, change)
            drawing = _draw(
                stored,
                opened.members,
                read.excluded,
                card,
                shared_drawn=access.display.show_shared,
                checks=opened.checks,
            )
            decisions = _changed_decisions(stored.decisions, change, drawing)
            if len(json.dumps(decisions, ensure_ascii=False).encode("utf-8")) > MAX_DECISIONS_BYTES:
                raise ChangeNotAcceptedError("the decisions are larger than a plan keeps")
            cursor = connection.cursor()
            saved = plan_store.save_decisions(
                cursor,
                plan_id=plan_id,
                asker_user_id=access.user_id,
                group_id=access.group_id,
                rule_version=matcher.RULE_VERSION,
                expected_version=change.expected_preview_version,
                decisions=decisions,
                max_patches=MAX_PATCHES_PER_PLAN,
            )
            if not saved:

                connection.rollback()
                _refuse_a_stale_change(_open(connection, plan_id, access=access, card_index=card_index).stored, change)
                raise PreviewVersionConflictError("the plan changed while the change was being saved")
            stored = plan_store.read(cursor, plan_id)
            view = _render(
                stored,
                opened.members,
                read.excluded,
                card,
                shared_drawn=access.display.show_shared,
                checks=opened.checks,
            )
            connection.commit()
            return view
        except psycopg2.Error as exc:
            raise _database_failure("change", exc) from None


def _refuse_a_stale_change(stored: plan_store.StoredPlan, change: PlanChange) -> None:
    if stored.patch_count >= MAX_PATCHES_PER_PLAN:
        raise TooManyPatchesError("too many changes to this plan")
    if change.expected_preview_version != stored.preview_version:
        raise PreviewVersionConflictError("the plan is at another version")


def _reusable_plan(
    connection,
    *,
    access: AccessContext,
    card_index: SourceCardIndex,
    card: ResolvedCard,
    content_sha256: str,
    parser_version: str,
    digest: str,
    truncated: bool,
) -> _Opened | None:


    cursor = connection.cursor()
    plan_id = plan_store.live_plan_id_of(cursor, asker_user_id=access.user_id)
    stored = plan_store.read(cursor, plan_id) if plan_id else None


    if (
        stored is None
        or stored.card_id != card.card_id
        or stored.content_sha256 != content_sha256
        or stored.parser_version != parser_version
        or stored.population_digest != digest
        or ("population_truncated" in stored.blocked_reasons) != truncated
    ):
        return None
    try:

        return _open(connection, stored.plan_id, access=access, card_index=card_index)
    except PlanNotUsableError:
        return None


def _changed_decisions(current: dict, change: PlanChange, drawing: "_Drawing") -> dict:


    decisions = copy.deepcopy(current)

    if change.reset:
        if change.operations or change.pairings or change.near_decisions or change.target is not None:
            raise ChangeNotAcceptedError("a reset carries nothing else")
        return {}

    if change.target is not None:


        if change.operations or change.pairings or change.near_decisions:
            raise ChangeNotAcceptedError("a confirmation carries nothing else")
        if not change.target.confirmed:
            decisions.pop("confirmed_deletes", None)
            return decisions
        if change.target.deletes_fingerprint is None:
            raise ChangeNotAcceptedError("a confirmation names the set it confirms")
        if change.target.deletes_fingerprint != drawing.deletes_fingerprint:
            raise PreviewVersionConflictError("the set to delete is not the one that was confirmed")
        decisions["confirmed_deletes"] = drawing.deletes_fingerprint
        return decisions

    changes = (
        len(change.operations)
        + sum(max(len(pairing.pairs), 1) for pairing in change.pairings)
        + len(change.near_decisions)
    )
    if not 1 <= changes <= MAX_CHANGES_PER_PATCH:
        raise ChangeNotAcceptedError("a change carries between 1 and 500 items")


    excluded = set(decisions.get("excluded", []))
    restored = set(decisions.get("included", []))
    after = decisions.setdefault("after", {})
    seen: set[str] = set()
    for item in change.operations:
        operation = drawing.operations.get(item.operation_id)
        if operation is None or item.operation_id in seen:
            raise ChangeNotAcceptedError("unknown operation")
        seen.add(item.operation_id)
        key = operation["key"]
        fields = item.after.model_fields_set if item.after is not None else set()
        if item.included is None and not fields:
            raise ChangeNotAcceptedError("an operation change changes something")
        if item.included is not None:
            if not operation["cancellable"]:
                raise ChangeNotAcceptedError("this operation cannot be cancelled or restored")
            if item.included:
                excluded.discard(key)
                if not operation["default_included"]:
                    restored.add(key)
            else:
                restored.discard(key)
                if operation["default_included"]:
                    excluded.add(key)
        for name in sorted(fields):
            if name not in operation["editable"]:
                raise ChangeNotAcceptedError("the field cannot be edited")
            value = getattr(item.after, name)
            edited = after.setdefault(key, {})
            if value is None:
                edited.pop(name, None)
            else:
                edited[name] = value
            if not edited:
                del after[key]
    decisions["excluded"] = sorted(excluded)
    decisions["included"] = sorted(restored)

    pairings = decisions.setdefault("pairings", {})
    refs: set[str] = set()
    for item in change.pairings:
        group = drawing.groups.get(item.group_ref)
        if group is None or item.group_ref in refs:
            raise ChangeNotAcceptedError("unknown group")
        refs.add(item.group_ref)
        if not item.pairs:
            pairings.pop(item.group_ref, None)
            continue
        pair_lines = [pair.line for pair in item.pairs]
        pair_details = [pair.detail_id for pair in item.pairs]
        if (
            not set(pair_lines) <= group["lines"]
            or not set(pair_details) <= group["existing"]
            or len(set(pair_lines)) != len(pair_lines)
            or len(set(pair_details)) != len(pair_details)
            or len(item.pairs) != min(len(group["lines"]), len(group["existing"]))
        ):
            raise ChangeNotAcceptedError("the pairs do not fit the group")
        pairings[item.group_ref] = [[pair.line, pair.detail_id] for pair in item.pairs]

    near = decisions.setdefault("near", {})
    judged: set[tuple[int, int]] = set()
    for item in change.near_decisions:
        candidate = (item.line, item.detail_id)
        if candidate not in drawing.near or candidate in judged:
            raise ChangeNotAcceptedError("unknown candidate")
        judged.add(candidate)
        key = f"{item.line}:{item.detail_id}"
        if item.decision is None:
            near.pop(key, None)
        else:
            near[key] = item.decision


    same_lines: Counter = Counter()
    same_details: Counter = Counter()
    for key, decision in near.items():
        if decision == "same":
            line_ref, detail_id = key.split(":")
            same_lines[line_ref] += 1
            same_details[detail_id] += 1
    if any(count > 1 for count in same_lines.values()) or any(count > 1 for count in same_details.values()):
        raise ChangeNotAcceptedError("a row is the same purchase as one row only")

    return {name: value for name, value in decisions.items() if value}


def _reason_for(visibility: str) -> str | None:
    if visibility == HIDDEN:
        return REASON_OWNER
    if visibility == SHARED_NOT_SHOWN:
        return REASON_SHARED
    return None


def _stronger(current: str | None, new: str) -> str:
    return REASON_OWNER if REASON_OWNER in (current, new) else new


def _line_key(line: dict) -> tuple[date, int]:
    return date.fromisoformat(line["usage_day"]), int(line["amount"])


def _days_by_amount(keys: Iterable[tuple[date, int]]) -> dict[int, set[int]]:


    index: dict[int, set[int]] = {}
    for day, amount in keys:
        index.setdefault(amount, set()).add(day.toordinal())
    return index


def _is_near_any(member: Member, days_by_amount: dict[int, set[int]]) -> bool:


    days = days_by_amount.get(member.signed_amount)
    if not days:
        return False
    ordinal = member.usage_day.toordinal()
    return any(ordinal + diff in days for diff in range(-matcher.NEAR_DAYS, matcher.NEAR_DAYS + 1))


def _chosen_pairs(chosen, shown_lines: Sequence[int], own_existing: Sequence[Member]):


    if not chosen:
        return None
    by_detail = {member.detail_id: member for member in own_existing}
    lines_used: set[int] = set()
    details_used: set[int] = set()
    pairs = []
    for line_ref, detail_id in chosen:
        line_ref, detail_id = int(line_ref), int(detail_id)
        if line_ref not in shown_lines or detail_id not in by_detail:
            return None
        if line_ref in lines_used or detail_id in details_used:
            return None
        lines_used.add(line_ref)
        details_used.add(detail_id)
        pairs.append((line_ref, by_detail[detail_id]))
    if len(pairs) != min(len(shown_lines), len(own_existing)):
        return None
    return pairs


@dataclass(frozen=True)
class _Drawing:


    view: dict


    operations: dict

    groups: dict

    near: frozenset
    deletes_fingerprint: str
    effect_fingerprint: str

    payment_months: frozenset


def _render(
    stored: plan_store.StoredPlan,
    members: Sequence[Member],
    excluded: dict[str, int],
    card: ResolvedCard,
    *,
    shared_drawn: bool,
    checks: _Checks,
) -> PlanView:


    return PlanView.model_validate(
        _draw(stored, members, excluded, card, shared_drawn=shared_drawn, checks=checks).view
    )


_OUTSIDE_THE_FINGERPRINT = frozenset({"expires_at", "preview_version"})


def _effect_fingerprint(secret: str, view: dict) -> str:


    payload = json.dumps(
        {name: value for name, value in view.items() if name not in _OUTSIDE_THE_FINGERPRINT},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    return hmac.new(secret.encode("ascii"), b"effect:" + payload.encode("utf-8"), hashlib.sha256).hexdigest()


def _draw(
    stored: plan_store.StoredPlan,
    members: Sequence[Member],
    excluded: dict[str, int],
    card: ResolvedCard,
    *,
    shared_drawn: bool,
    checks: _Checks,
) -> _Drawing:


    truncated = "population_truncated" in stored.blocked_reasons
    by_id = {member.detail_id: member for member in members}
    lines = {int(line["line"]): line for line in stored.lines}
    matching = stored.matching
    secret = matching["secret"]
    decisions = stored.decisions
    near_pairs = [(int(line), int(detail_id)) for line, detail_id in matching.get("near", [])]


    crowded = {int(line_ref) for line_ref in matching["crowded_lines"]}
    kept_before = {int(detail_id) for detail_id in matching.get("kept", [])}


    entries = [
        ({"lines": group["lines"], "existing": group["existing"]}, f"G:{index}", None)
        for index, group in enumerate(matching["groups"])
    ] + [
        ({"lines": [line_ref], "existing": [detail_id]}, f"F:{int(line_ref)}", basis)
        for line_ref, detail_id, basis in matching.get("fixed", [])
    ]

    def entry_key(entry) -> tuple[str, int]:
        group = entry[0]
        if group["lines"]:
            line = lines[int(group["lines"][0])]
            return line["usage_day"], int(line["amount"])
        member = by_id[int(group["existing"][0])]
        return member.usage_day.isoformat(), member.signed_amount


    entries.sort(key=entry_key)

    held_lines: list[dict] = []

    def hold_line(ref: int, reason: str) -> None:
        line = lines[ref]
        held_lines.append(
            {
                "line": ref,
                "usage_day": line["usage_day"],
                "signed_amount": line["amount"],
                "merchant": line["merchant"],
                "reason": reason,
            }
        )


    blocked: dict[int, str] = {}
    for line_ref, detail_id in near_pairs:
        reason = _reason_for(by_id[detail_id].visibility)
        if reason:
            blocked[line_ref] = _stronger(blocked.get(line_ref), reason)
    if crowded:


        unseen_residual: dict[tuple[int, int], str] = {}
        for group in matching["groups"]:
            if group["lines"]:
                continue
            for detail_id in group["existing"]:
                member = by_id[int(detail_id)]
                reason = _reason_for(member.visibility)
                if reason:
                    key = (member.signed_amount, member.usage_day.toordinal())
                    unseen_residual[key] = _stronger(unseen_residual.get(key), reason)
        for line_ref in sorted(crowded):
            day, amount = _line_key(lines[line_ref])
            for diff in _NEAR_DAY_DIFFS:
                reason = unseen_residual.get((amount, day.toordinal() + diff))
                if reason:
                    blocked[line_ref] = _stronger(blocked.get(line_ref), reason)


    shown_near = sorted(
        (line_ref, detail_id)
        for line_ref, detail_id in near_pairs
        if by_id[detail_id].visibility == VISIBLE and line_ref not in blocked
    )


    unseen_keys: set[tuple[date, int]] = set()
    for group, _, _ in entries:
        if group["lines"] and any(by_id[int(i)].visibility != VISIBLE for i in group["existing"]):
            unseen_keys.update(_line_key(lines[int(ref)]) for ref in group["lines"])
    unseen_keys.update(_line_key(lines[ref]) for ref in blocked)


    held_days = _days_by_amount(unseen_keys | {_line_key(lines[ref]) for ref in crowded})


    judged = decisions.get("near", {})
    same_of_line: dict[int, int] = {}
    same_of_detail: dict[int, int] = {}
    for line_ref, detail_id in shown_near:
        if judged.get(f"{line_ref}:{detail_id}") != "same":
            continue
        if line_ref in same_of_line or detail_id in same_of_detail:
            continue
        same_of_line[line_ref] = detail_id
        same_of_detail[detail_id] = line_ref
    pending_lines: set[int] = set()
    pending_details: set[int] = set()
    for line_ref, detail_id in shown_near:
        if same_of_line.get(line_ref) == detail_id:
            continue
        decision = judged.get(f"{line_ref}:{detail_id}")
        line_used, detail_used = line_ref in same_of_line, detail_id in same_of_detail
        if decision != "same" and (decision == "different" or line_used or detail_used):

            continue
        if not line_used:
            pending_lines.add(line_ref)
        if not detail_used:
            pending_details.add(detail_id)


    scope_fields = ["scope"] if shared_drawn else []
    chosen = decisions.get("pairings", {})
    cancelled_keys = set(decisions.get("excluded", []))
    restored_keys = set(decisions.get("included", []))
    edits = decisions.get("after", {})

    def is_included(key: str, default: bool) -> bool:
        if key in cancelled_keys:
            return False
        return default or key in restored_keys

    groups: list[dict] = []
    operation_index: dict[str, dict] = {}
    group_index: dict[str, dict] = {}
    counts = {"create": 0, "update": 0, "unchanged": 0, "delete": 0}
    cancelled = 0
    withheld_count = 0
    created_total = 0
    deleted_total = 0
    deleted_ids: list[int] = []

    written_days: set[date] = set()
    used_lines: set[int] = set()
    used_details: set[int] = set()


    matched_lines = 0

    for group, ref_key, fixed_basis in entries:
        existing = [by_id[int(detail_id)] for detail_id in group["existing"]]
        line_refs = [int(ref) for ref in group["lines"]]
        shown_existing = [member for member in existing if member.visibility == VISIBLE]
        unseen = [member for member in existing if member.visibility != VISIBLE]

        if line_refs and unseen:


            reason = REASON_OWNER if any(member.visibility == HIDDEN for member in unseen) else REASON_SHARED
            for ref in line_refs:
                hold_line(ref, reason)
            continue

        shown_lines = []
        for ref in line_refs:
            if ref in blocked:
                hold_line(ref, blocked[ref])
            else:
                shown_lines.append(ref)

        own_existing = [member for member in shown_existing if member.detail_id not in same_of_detail]
        adopted = {ref: by_id[same_of_line[ref]] for ref in shown_lines if ref in same_of_line}
        if not shown_lines and not own_existing:
            continue

        n, m = len(shown_lines), len(own_existing)
        matched_lines += min(n, m + len(adopted))
        if shown_lines:
            usage_day = lines[shown_lines[0]]["usage_day"]
            signed_amount = lines[shown_lines[0]]["amount"]
        else:
            usage_day = own_existing[0].usage_day.isoformat()
            signed_amount = own_existing[0].signed_amount
        group_ref = _derived(secret, "nlgr_", ref_key)

        hold_reasons = sorted(
            {member.hold for member in [*own_existing, *adopted.values()] if member.hold}
        )
        status = "resolved"

        planned: list[tuple[str, int | None, Member | None]] = []
        if n and m:
            if n == 1 and m == 1:
                pairs = [(shown_lines[0], own_existing[0])]
            else:


                group_index[group_ref] = {
                    "lines": frozenset(shown_lines),
                    "existing": frozenset(member.detail_id for member in own_existing),
                }
                pairs = _chosen_pairs(chosen.get(group_ref), shown_lines, own_existing)
            if pairs is None:
                status = "needs_choice"
            else:
                paired_lines = {line_ref for line_ref, _ in pairs}
                paired_details = {member.detail_id for _, member in pairs}
                planned += [("pair", line_ref, member) for line_ref, member in pairs]
                planned += [("create", ref, None) for ref in shown_lines if ref not in paired_lines]
                planned += [
                    ("delete", None, member) for member in own_existing if member.detail_id not in paired_details
                ]
        elif n:
            if any(ref in crowded for ref in shown_lines):


                hold_reasons.append(REASON_CROWDED)
            elif any(ref in pending_lines for ref in shown_lines):
                hold_reasons.append(REASON_NEAR)
            else:
                planned = [
                    ("pair", ref, adopted[ref]) if ref in adopted else ("create", ref, None)
                    for ref in shown_lines
                ]
        else:
            if any(
                member.detail_id in pending_details or _is_near_any(member, held_days)
                for member in own_existing
            ):
                hold_reasons.append(REASON_NEAR)
            else:
                planned = [("delete", None, member) for member in own_existing]
        if truncated:


            hold_reasons.append("population_truncated")
        if hold_reasons:
            status = "held"


        if status == "resolved":
            touched_lines = [line_ref for _, line_ref, _ in planned if line_ref is not None]
            touched_details = [member.detail_id for _, _, member in planned if member is not None]
            if set(touched_lines) & used_lines or set(touched_details) & used_details:
                status = "held"
                hold_reasons = sorted({*hold_reasons, "decision_conflict"})
            else:
                used_lines.update(touched_lines)
                used_details.update(touched_details)

        operations: list[dict] = []
        if status == "resolved":
            for base, line_ref, member in planned:
                protected: list[str] = []
                withheld: list[str] = []
                if base == "create":
                    key = _create_key(line_ref)
                    after = {
                        "merchant": lines[line_ref]["merchant"],
                        "scope": (edits.get(key, {}).get("scope") if shared_drawn else None) or "personal",
                    }
                    kind, changes, included, editable = "create", [], True, list(scope_fields)

                    cancellable, default_included = False, True
                    created_total += int(lines[line_ref]["amount"])
                elif base == "pair":
                    key = _pair_key(line_ref, member.detail_id)
                    before = {"merchant": member.display.merchant, "scope": member.display.scope}

                    edit = edits.get(key, {})
                    wanted = dict(before)
                    if member.writable:
                        csv_merchant = lines[line_ref]["merchant"]
                        if edit.get("merchant"):
                            wanted["merchant"] = edit["merchant"]
                        elif member.display.merchant_overwritable:
                            wanted["merchant"] = csv_merchant
                        elif member.display.merchant != csv_merchant:


                            protected = ["merchant"]
                        if shared_drawn:
                            wanted["scope"] = edit.get("scope") or member.display.scope

                    cancellable, default_included = True, fixed_basis != statement_store.RESERVED
                    included = is_included(key, default_included)

                    editable = ["merchant", *scope_fields] if member.writable and included else []
                    after = wanted if included else before
                    changes = [name for name in ("merchant", "scope") if after[name] != before[name]]

                    kind = "update" if any(wanted[name] != before[name] for name in before) else "unchanged"
                    if included:
                        written_days.add(member.display.usage_date.date())
                    else:
                        protected = []
                else:
                    key = _delete_key(member.detail_id)
                    after, changes, editable = None, [], []

                    withheld = list(member.display.dependents)

                    cancellable, default_included = not withheld, member.detail_id not in kept_before
                    included = cancellable and is_included(key, default_included)
                    kind = "delete"
                    if included:
                        deleted_total += member.display.amount
                        deleted_ids.append(member.detail_id)
                        written_days.add(member.display.usage_date.date())
                operation_id = _derived(secret, "nlop_", key)
                operation_index[operation_id] = {
                    "key": key,
                    "base": base,
                    "editable": tuple(editable),
                    "cancellable": cancellable,
                    "default_included": default_included,
                }
                operations.append(
                    {
                        "operation_id": operation_id,
                        "kind": kind,
                        "line": line_ref,
                        "detail_id": member.detail_id if member is not None else None,
                        "changes": changes,
                        "included": included,
                        "cancellable": cancellable,
                        "after": after,
                        "editable": editable,
                        "protected": protected,
                        "withheld": withheld,
                    }
                )
                if included:
                    counts[kind] += 1
                elif withheld:
                    withheld_count += 1
                else:
                    cancelled += 1

        drawn_existing = [*own_existing, *adopted.values()]
        kept = sum(1 for base, _, _ in planned if base == "pair") if status == "resolved" else min(n, m)
        groups.append(
            {
                "group_ref": group_ref,


                "group_no": len(groups) + 1,
                "usage_day": usage_day,
                "signed_amount": signed_amount,
                "lines": [
                    {"line": ref, "merchant": lines[ref]["merchant"], "note": lines[ref]["note"]}
                    for ref in shown_lines
                ],
                "existing": [
                    {
                        "detail_id": member.detail_id,
                        "usage_date": member.display.usage_date.isoformat(),
                        "amount": member.display.amount,
                        "merchant": member.display.merchant,
                        "category": member.display.category,
                        "scope": member.display.scope,
                        "is_edited": member.display.is_edited,
                        "origin": member.origin,
                    }
                    for member in drawn_existing
                ],
                "keep": kept,
                "create": (
                    sum(1 for base, _, _ in planned if base == "create")
                    if status == "resolved" else max(n - m, 0)
                ),
                "delete": (
                    sum(1 for base, _, _ in planned if base == "delete")
                    if status == "resolved" else max(m - n, 0)
                ),
                "status": status,
                "hold_reasons": hold_reasons,
                "operations": operations,
            }
        )

    visible_members = [member for member in members if member.visibility == VISIBLE]
    hidden_members = [member for member in members if member.visibility == HIDDEN]
    shared_members = [member for member in members if member.visibility == SHARED_NOT_SHOWN]


    skipped_lines = []
    for line_ref, reason, detail_id in sorted(matching.get("skipped", [])):
        unseen_as = checks.unseen_saved.get(int(detail_id))
        if unseen_as is not None:
            hold_line(int(line_ref), _reason_for(unseen_as))
            continue
        skipped_lines.append(
            {
                "line": int(line_ref),
                "usage_day": lines[int(line_ref)]["usage_day"],
                "signed_amount": lines[int(line_ref)]["amount"],
                "merchant": lines[int(line_ref)]["merchant"],
                "reason": reason,
            }
        )


    unseen_kinds = set(checks.unseen_saved.values())


    deletes_fingerprint = hashlib.sha256(
        ",".join(str(detail_id) for detail_id in sorted(deleted_ids)).encode("ascii")
    ).hexdigest()[:32]
    confirmed = not deleted_ids or decisions.get("confirmed_deletes") == deletes_fingerprint


    undecided = {held["line"] for held in held_lines} | {
        line["line"] for group in groups if group["status"] != "resolved" for line in group["lines"]
    }
    if crowded - undecided:
        raise RuntimeError("a line with too many near candidates was drawn as decided")

    blocked_reasons = []
    if any(group["status"] != "resolved" for group in groups):
        blocked_reasons.append(BLOCKED_UNRESOLVED)


    if (
        hidden_members
        or any(not member.writable for member in visible_members)
        or HIDDEN in unseen_kinds
        or checks.unwritable_saved
    ):
        blocked_reasons.append(BLOCKED_OTHER_MEMBERS)
    if shared_members or SHARED_NOT_SHOWN in unseen_kinds:
        blocked_reasons.append(BLOCKED_SHARED)
    if not confirmed:
        blocked_reasons.append(BLOCKED_TARGET)
    payment_months = frozenset(
        {stored.payment_month}
        | {month for month in (_payment_month_of(day, checks.config) for day in written_days) if month is not None}
    )
    if payment_months & checks.paid_months:
        blocked_reasons.append(BLOCKED_PAID)
    if checks.origin_mismatch:
        blocked_reasons.append(BLOCKED_ORIGINS)


    if (
        stored.parser_version == UNCONFIRMED_PARSER_VERSION
        and matched_lines * 100 < len(visible_members) * MIN_MATCHED_PERCENT
    ):
        blocked_reasons.append(BLOCKED_NO_MATCH)
    held_for = set(stored.blocked_reasons) | {member.hold for member in visible_members if member.hold}


    if counts["create"] and checks.new_rows_card != card.card_id:
        held_for.add(population.HOLD_CARD_UNRESOLVED)
    blocked_reasons += sorted(held_for)

    existing_display_total = sum(member.display.amount for member in visible_members)
    view = {
        "plan_id": stored.plan_id,
        "preview_version": stored.preview_version,
        "rule_version": stored.rule_version,
        "expires_at": stored.expires_at.isoformat(),
        "statement": {
            "payment_month": month_text(stored.payment_month),
            "card_label": card.label,
            "currency": stored.currency,
            "line_count": len(lines),
            "signed_total": sum(int(line["amount"]) for line in lines.values()),
        },
        "target": {
            "window_from": stored.window_from.isoformat(),
            "window_to": (stored.window_to_exclusive - timedelta(days=1)).isoformat(),
            "confirmed": confirmed,
            "deletes_fingerprint": deletes_fingerprint,
            "excluded": dict(excluded),
        },
        "applicable": not blocked_reasons,
        "blocked_reasons": blocked_reasons,
        "groups": groups,
        "near_candidates": [
            {
                "line": line_ref,
                "detail_id": detail_id,
                "day_diff": (
                    by_id[detail_id].usage_day - date.fromisoformat(lines[line_ref]["usage_day"])
                ).days,
                "decision": (
                    judged.get(f"{line_ref}:{detail_id}")
                    if judged.get(f"{line_ref}:{detail_id}") in ("same", "different") else None
                ),
            }
            for line_ref, detail_id in shown_near
        ],
        "held_lines": sorted(held_lines, key=lambda held: held["line"]),
        "skipped_lines": skipped_lines,


        "hidden": {"rows": len(hidden_members)},
        "shared_not_shown": {"rows": len(shared_members)},
        "summary": {
            "csv_count": len(lines),
            "csv_signed_total": sum(int(line["amount"]) for line in lines.values()),
            "existing_count": len(visible_members),
            "existing_display_total": existing_display_total,
            "create": counts["create"],
            "update": counts["update"],
            "unchanged": counts["unchanged"],
            "delete": counts["delete"],
            "cancelled": cancelled,
            "withheld": withheld_count,
            "skipped": len(skipped_lines),
            "needs_choice_groups": sum(1 for group in groups if group["status"] == "needs_choice"),
            "held_groups": sum(1 for group in groups if group["status"] == "held"),
            "planned_count": len(visible_members) + counts["create"] - counts["delete"],
            "planned_display_total": existing_display_total + created_total - deleted_total,
        },
    }
    effect_fingerprint = _effect_fingerprint(secret, view)
    view["effect_fingerprint"] = effect_fingerprint
    return _Drawing(
        view=view,
        operations=operation_index,
        groups=group_index,
        near=frozenset(shown_near),
        deletes_fingerprint=deletes_fingerprint,
        effect_fingerprint=effect_fingerprint,
        payment_months=payment_months,
    )
