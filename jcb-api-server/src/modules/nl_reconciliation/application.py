

from __future__ import annotations

import dataclasses
import hmac
from datetime import date

import psycopg2

from src.domain.calendar_months import month_text
from src.infrastructure import origin_stamp
from src.infrastructure.household_write_lock import (
    REQUEST_WAIT_MS,
    LedgerBusyError,
    acquire_household_write_lock,
    is_busy,
)
from src.infrastructure.postgres import postgres_connection
from src.modules.group_display_settings.repository import PostgresGroupDisplaySettingsRepository
from src.modules.nl_reconciliation import (
    application_store,
    effects,
    history_outbox,
    ledger_writer,
    plan_store,
    population,
    service,
    statement_store,
)
from src.modules.nl_reconciliation.failure import ApplicationFailedError
from src.modules.nl_reconciliation.schemas import NlReconciliationResult, PlanApplication
from src.modules.nl_reconciliation.service import PlanNotUsableError, PreviewVersionConflictError
from src.modules.payment_flow.card_index import SourceCardIndex
from src.security.models import AccessContext

__all__ = [
    "AlreadyAppliedError",
    "ApplicationFailedError",
    "EffectChangedError",
    "NotApplicableError",
    "apply_reconciliation_plan",
    "hold_access",
    "read_application_result",
]


class EffectChangedError(RuntimeError):
    pass


class NotApplicableError(RuntimeError):
    pass


class AlreadyAppliedError(RuntimeError):
    pass


def _database_failure(stage: str, exc: psycopg2.Error) -> Exception:


    if is_busy(exc):
        return LedgerBusyError()
    return ApplicationFailedError(
        stage,
        sqlstate=getattr(exc, "pgcode", None),
        constraint=getattr(getattr(exc, "diag", None), "constraint_name", None),
    )


def _result(application: application_store.Application) -> NlReconciliationResult:
    return NlReconciliationResult.model_validate(
        {
            "plan_id": application.plan_id,
            "applied_at": application.applied_at.isoformat(),
            "payment_month": month_text(application.payment_month),
            "statement_version": application.statement_version,
            "counts": application.counts,
            "exceptions": application.exceptions,


            "complete": not any(application.exceptions.values()),
        }
    )


def _recorded(cursor, plan_id: str, key_sha256: str, *, access: AccessContext) -> NlReconciliationResult | None:
    application = application_store.read(
        cursor, plan_id=plan_id, asker_user_id=access.user_id, group_id=access.group_id
    )
    if application is None:
        return None
    if not hmac.compare_digest(application.key_sha256, key_sha256):
        raise AlreadyAppliedError("the plan was applied by another request")
    return _result(application)


_HOLD_THE_ROWS_THE_GATE_READS = """
SELECT u.user_id FROM users AS u WHERE u.group_id = %(group)s ORDER BY u.user_id FOR SHARE OF u;
SELECT p.viewer_user_id FROM group_personal_ledger_grants AS p
 WHERE p.group_id = %(group)s ORDER BY p.viewer_user_id, p.target_user_id FOR SHARE OF p;
SELECT hc.card_id FROM household_cards AS hc WHERE hc.group_id = %(group)s ORDER BY hc.card_id FOR SHARE OF hc;
SELECT m.card_id FROM household_card_members AS m
  JOIN household_cards AS hc ON hc.card_id = m.card_id
 WHERE hc.group_id = %(group)s ORDER BY m.card_id, m.user_id, m.card_type_id, m.account_id FOR SHARE OF m;
SELECT ucc.user_id FROM user_credit_cards AS ucc
  JOIN users AS u ON u.user_id = ucc.user_id
 WHERE u.group_id = %(group)s ORDER BY ucc.user_id, ucc.card_type_id, ucc.account_id FOR SHARE OF ucc
"""


def hold_access(connection, access: AccessContext) -> AccessContext | None:


    cursor = connection.cursor()
    cursor.execute(
        "SELECT u.group_id, u.active FROM users AS u WHERE u.user_id = %s FOR SHARE OF u", (access.user_id,)
    )
    row = cursor.fetchone()
    if row is None or not row[1] or row[0] != access.group_id:
        return None
    cursor.execute("SELECT g.group_id FROM groups AS g WHERE g.group_id = %s FOR SHARE OF g", (access.group_id,))
    if cursor.fetchone() is None:
        return None
    cursor.execute(_HOLD_THE_ROWS_THE_GATE_READS, {"group": access.group_id})
    state = PostgresGroupDisplaySettingsRepository(connection).load(
        group_id=access.group_id, current_user_id=access.user_id
    )
    return dataclasses.replace(
        access, display=state.settings, readable_personal_user_ids=state.readable_personal_user_ids
    )


def _access_now(connection, access: AccessContext) -> AccessContext:
    now = hold_access(connection, access)
    if now is None:
        raise PlanNotUsableError(service.REFUSAL)
    return now


def _confirmed_drawing(opened, application: PlanApplication, *, access: AccessContext):


    if application.expected_preview_version != opened.stored.preview_version:
        raise PreviewVersionConflictError("the plan is at another version")
    drawing = service.draw_plan(opened, access=access)
    if drawing.view["blocked_reasons"]:
        raise NotApplicableError("the plan cannot be applied as it is")
    if not hmac.compare_digest(drawing.effect_fingerprint, application.effect_fingerprint):
        raise EffectChangedError("the plan no longer draws what was confirmed")
    return drawing


def apply_reconciliation_plan(
    plan_id: str, application: PlanApplication, *, access: AccessContext, card_index: SourceCardIndex
) -> NlReconciliationResult:
    if not service.is_plan_id(plan_id):
        raise PlanNotUsableError(service.REFUSAL)
    key_sha256 = application_store.key_digest(plan_id, application.idempotency_key)
    stage = "preview"
    with postgres_connection() as connection:
        try:

            recorded = _recorded(connection.cursor(), plan_id, key_sha256, access=access)
            if recorded is not None:
                return recorded
            try:
                opened = service.open_plan(connection, plan_id, access=access, card_index=card_index)
                _confirmed_drawing(opened, application, access=access)


                service.refuse_a_changed_window(connection, opened, access=access)
            except (PlanNotUsableError, PreviewVersionConflictError, NotApplicableError, EffectChangedError):


                recorded = _recorded(connection.cursor(), plan_id, key_sha256, access=access)
                if recorded is not None:
                    return recorded
                raise

            connection.rollback()

            stage = "lock"
            cursor = connection.cursor()
            acquire_household_write_lock(cursor, [access.group_id], wait_ms=REQUEST_WAIT_MS)

            recorded = _recorded(cursor, plan_id, key_sha256, access=access)
            if recorded is not None:
                return recorded
            now = _access_now(connection, access)
            stage = "open"
            if not plan_store.claim(cursor, plan_id=plan_id, asker_user_id=now.user_id, group_id=now.group_id):
                raise PlanNotUsableError(service.REFUSAL)

            opened = service.open_plan(connection, plan_id, access=now, card_index=card_index, whole_window=True)
            drawing = _confirmed_drawing(opened, application, access=now)

            stage = "write"
            written = write_plan_effects(connection, opened, drawing, access=now, key_sha256=key_sha256)
            stage = "commit"
            connection.commit()
            return _result(written)
        except psycopg2.Error as exc:
            failure = _database_failure(stage, exc)
        raise failure from None


def write_plan_effects(
    connection, opened, drawing, *, access: AccessContext, key_sha256: str
) -> application_store.Application:
    cursor = connection.cursor()
    stored = opened.stored
    group_id = access.group_id
    planned = effects.effects_of(drawing.view)
    lines = {int(line["line"]): line for line in stored.lines}


    writable = {member.detail_id for member in opened.members if member.writable}
    named = {
        item.detail_id
        for group in (planned.adoptions, planned.reservations, planned.deletions, planned.keepings)
        for item in group
    }
    if not named <= writable:
        raise ApplicationFailedError("unwritable_row")


    known = writable | opened.saved_ids

    recorded = statement_store.record_statement(
        cursor,
        group_id=group_id,
        card_id=stored.card_id,
        currency=stored.currency,
        payment_month=stored.payment_month,
        content_sha256=stored.content_sha256,
        parser_version=stored.parser_version,
        lines=stored.lines,
    )
    line_id = recorded.line_ids

    application = application_store.insert(
        cursor,
        plan_id=stored.plan_id,
        asker_user_id=access.user_id,
        group_id=group_id,
        key_sha256=key_sha256,
        statement_id=recorded.statement_id,
        statement_version=recorded.version_no,
        payment_month=stored.payment_month,
        counts=planned.counts,
        exceptions=planned.exceptions,
    )


    ledger_writer.retire_absent_rows(
        cursor, access=access, detail_ids=[item.detail_id for item in planned.deletions]
    )


    assigned = {item.detail_id: line_id[item.line] for item in planned.adoptions}
    assignments = [*assigned.items(), *((0, line_id[item.line]) for item in planned.creations)]
    displaced = ledger_writer.release_line_adoptions(
        cursor, access=access, assignments=assignments, retired=False
    )

    if not displaced <= known:
        raise ApplicationFailedError("displaced_row")

    displaced |= ledger_writer.release_line_adoptions(
        cursor, access=access, assignments=assignments, retired=True
    )


    created = ledger_writer.insert_created_rows(
        cursor,
        access=access,
        currency=stored.currency,
        rows=[
            (
                ledger_writer.transaction_id_for(plan_id=stored.plan_id, line=item.line),
                line_id[item.line],
                date.fromisoformat(lines[item.line]["usage_day"]),
                int(lines[item.line]["amount"]),
                lines[item.line]["merchant"],
                item.scope,
            )
            for item in planned.creations
        ],
    )
    created_of = {
        item.line: created[ledger_writer.transaction_id_for(plan_id=stored.plan_id, line=item.line)]
        for item in planned.creations
    }


    ledger_writer.adopt_statement_lines(
        cursor,
        access=access,
        currency=stored.currency,
        rows=[
            (
                item.detail_id,
                line_id[item.line],
                date.fromisoformat(lines[item.line]["usage_day"]),
                int(lines[item.line]["amount"]),
                item.merchant,
                item.mark,
                item.scope,
            )
            for item in planned.adoptions
        ],
    )


    try:
        origin_stamp.stamp_origins(cursor, sorted(displaced - set(assigned)), group_ids=[group_id])
    except origin_stamp.OriginStampError as exc:
        raise ApplicationFailedError("origin_stamp", constraint=exc.constraint) from None


    live = statement_store.live_memberships(cursor, statement_id=recorded.statement_id, group_id=group_id)
    wanted: dict[int, tuple] = {}
    for item in planned.adoptions:
        wanted[item.detail_id] = (line_id[item.line], statement_store.PAIRED, item.day_diff)
    for item in planned.reservations:
        wanted[item.detail_id] = (line_id[item.line], statement_store.RESERVED, item.day_diff)
    for item in planned.creations:
        wanted[created_of[item.line]] = (line_id[item.line], statement_store.CREATED, 0)
    for item in planned.keepings:
        wanted[item.detail_id] = (None, item.basis, 0)
    released: set[int] = {
        live[item.detail_id].membership_id for item in planned.deletions if item.detail_id in live
    }
    holder_of = {membership.line_id: membership for membership in live.values() if membership.line_id is not None}
    inserted = []
    for detail_id, (wanted_line, basis, day_diff) in sorted(wanted.items()):
        current = live.get(detail_id)
        if current is not None and current.line_id == wanted_line and _stands(current.basis, basis):
            continue
        if current is not None:
            released.add(current.membership_id)


        holder = holder_of.get(wanted_line)
        if holder is not None and holder.detail_id != detail_id:
            if holder.detail_id not in known:
                raise ApplicationFailedError("displaced_row")
            released.add(holder.membership_id)
        inserted.append((detail_id, wanted_line, basis, day_diff))
    statement_store.release_memberships(
        cursor, statement_id=recorded.statement_id, group_id=group_id, membership_ids=released
    )
    statement_store.insert_memberships(
        cursor, statement_id=recorded.statement_id, group_id=group_id, plan_id=stored.plan_id, rows=inserted
    )


    newly = {detail_id: basis for detail_id, _, basis, _ in inserted}
    events = [(application_store.EVENT_CREATED, created_of[item.line], line_id[item.line], ()) for item in planned.creations]
    for item in planned.adoptions:
        changed = tuple(
            name
            for name, value in ((effects.CHANGED_MERCHANT, item.merchant), (effects.CHANGED_SCOPE, item.scope))
            if value is not None
        )
        if changed:
            events.append((application_store.EVENT_UPDATED, item.detail_id, line_id[item.line], changed))
        elif item.detail_id in newly:
            events.append((application_store.EVENT_ADOPTED, item.detail_id, line_id[item.line], ()))
    events += [
        (application_store.EVENT_UPDATE_DECLINED, item.detail_id, line_id[item.line], ())
        for item in planned.reservations
        if item.detail_id in newly
    ]
    events += [(application_store.EVENT_DELETED, item.detail_id, None, ()) for item in planned.deletions]
    events += [
        (
            application_store.EVENT_DELETE_WITHHELD if item.basis == statement_store.KEPT_DEPENDENT
            else application_store.EVENT_DELETE_KEPT,
            item.detail_id,
            None,
            (),
        )
        for item in planned.keepings
        if item.detail_id in newly
    ]
    application_store.insert_events(
        cursor, plan_id=stored.plan_id, group_id=group_id, statement_id=recorded.statement_id, events=events
    )


    transaction_ids = population.transaction_ids_of(
        connection, access=access, detail_ids=[detail_id for _, detail_id, _, _ in events]
    )
    history_outbox.enqueue(
        cursor,
        plan_id=stored.plan_id,
        group_id=group_id,
        payload=history_outbox.payload_of(
            application=application,
            group_id=group_id,
            asker_user_id=access.user_id,
            statement_id=recorded.statement_id,
            events=[
                (kind, detail_id, line, transaction_ids.get(detail_id), changed)
                for kind, detail_id, line, changed in events
            ],
        ),
    )

    if not plan_store.drop_applied(cursor, plan_id=stored.plan_id, asker_user_id=access.user_id, group_id=group_id):
        raise ApplicationFailedError("plan_row")


    if not population.created_rows_stand(
        connection, access=access, detail_ids=sorted(created_of.values()), card_id=stored.card_id
    ):
        raise ApplicationFailedError("created_rows")

    touched = {member.detail_id for member in opened.members} | set(created_of.values()) | displaced
    if origin_stamp.origin_differences_of(cursor, sorted(touched)):
        raise ApplicationFailedError("origins_disagree")


    if service.paid_payment_months(connection, access=access) & drawing.payment_months:
        raise NotApplicableError("a payment month was marked as paid while the plan was being applied")
    return application


def _stands(current: str, wanted: str) -> bool:


    adopted = (statement_store.PAIRED, statement_store.CREATED)
    if wanted == statement_store.PAIRED:
        return current in adopted
    if wanted == statement_store.RESERVED:
        return current in (*adopted, statement_store.RESERVED)
    return current == wanted


def read_application_result(plan_id: str, *, access: AccessContext) -> NlReconciliationResult:


    if not service.is_plan_id(plan_id):
        raise PlanNotUsableError(service.REFUSAL)
    with postgres_connection() as connection:
        try:
            application = application_store.read(
                connection.cursor(), plan_id=plan_id, asker_user_id=access.user_id, group_id=access.group_id
            )
            if application is None:
                raise PlanNotUsableError(service.REFUSAL)
            return _result(application)
        except psycopg2.Error as exc:
            failure = _database_failure("result", exc)
        raise failure from None
