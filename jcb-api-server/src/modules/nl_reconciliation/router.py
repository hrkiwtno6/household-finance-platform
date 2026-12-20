

from __future__ import annotations

import csv
import logging
import traceback
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from src.domain.idempotency import IdempotencyKeyInvalidError, IdempotencyKeyReusedError, checked_key
from src.domain.refusals import Refusal
from src.infrastructure.household_write_lock import LedgerBusyError
from src.infrastructure.postgres import DatabaseConfigurationError
from src.modules.nl_reconciliation.additions import (
    AccessWithdrawnError,
    AdditionFailedError,
    AdditionRefusedError,
    DuplicateRowsError,
    add_statement_rows,
)
from src.modules.nl_reconciliation.application import (
    AlreadyAppliedError,
    EffectChangedError,
    NotApplicableError,
    apply_reconciliation_plan,
    read_application_result,
)
from src.modules.nl_reconciliation.failure import ApplicationFailedError
from src.modules.nl_reconciliation.schemas import NlReconciliationResult, PlanApplication, PlanChange, PlanView
from src.modules.nl_reconciliation.service import (
    CardConfigurationError,
    CardNotRegisteredError,
    ChangeNotAcceptedError,
    ComparisonFailedError,
    ComparisonInProgressError,
    DeclaredPaymentMonthError,
    OpenPeriodError,
    PaymentMonthError,
    PlanNotUsableError,
    PreviewVersionConflictError,
    StatementNotComparableError,
    StatementTooLargeError,
    TooManyComparisonsError,
    TooManyPatchesError,
    change_plan,
    compare,
    read_plan,
)
from src.modules.nl_statement.parser import FormatError, MixedMonthsError, refusal_position
from src.modules.payment_flow.card_index import SourceCardIndex, get_source_card_index
from src.security.dependencies import build_group_access_context
from src.security.models import AccessContext

router = APIRouter(prefix="/nl-statements/reconciliations", tags=["nl-reconciliations"])

log = logging.getLogger(__name__)

OCTET_STREAM = "application/octet-stream"
MAX_BYTES = 4 * 1024 * 1024

JSON = "application/json"


MAX_CHANGE_BYTES = 256 * 1024
NOT_ACCEPTABLE = "the change is not acceptable"

MAX_APPLICATION_BYTES = 4 * 1024

COMPARE_QUERY: frozenset[str] = frozenset()
READ_QUERY: frozenset[str] = frozenset()
ADDITIONS_QUERY: frozenset[str] = frozenset()


def _refuse_unknown_query(request: Request, allowed: frozenset[str]) -> None:
    if set(request.query_params.keys()) - allowed:
        raise HTTPException(status_code=422, detail="unknown query parameter")


async def _statement_bytes(request: Request) -> bytes:
    if request.headers.get("content-type", "").split(";")[0].strip() != OCTET_STREAM:
        raise HTTPException(status_code=415, detail=f"send the statement as {OCTET_STREAM}")
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BYTES:
            raise HTTPException(status_code=413, detail="the statement is larger than this accepts")
    return body


async def _change_bytes(request: Request, *, limit: int = MAX_CHANGE_BYTES) -> bytes:
    if request.headers.get("content-type", "").split(";")[0].strip() != JSON:
        raise HTTPException(status_code=415, detail=f"send the change as {JSON}")
    too_large = HTTPException(status_code=413, detail="the change is larger than this accepts")


    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            oversized = int(declared) > limit
        except ValueError:


            oversized = False
        if oversized:
            raise too_large
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise too_large
    return bytes(body)


def _refuse(exc: Exception) -> Exception:


    if isinstance(exc, (LedgerBusyError, Refusal)):


        return exc
    kind = type(exc).__name__
    if isinstance(exc, IdempotencyKeyReusedError):

        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=422, detail={"code": "idempotency_key_reused"})
    if isinstance(exc, IdempotencyKeyInvalidError):
        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=422, detail={"code": "idempotency_key_invalid"})
    if isinstance(exc, DuplicateRowsError):

        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=409, detail={"code": exc.code, "lines": exc.lines})
    if isinstance(exc, AdditionRefusedError):

        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=409, detail={"code": exc.code})
    if isinstance(exc, AccessWithdrawnError):

        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=403, detail="User is not allowed")
    if isinstance(exc, MixedMonthsError):

        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=422, detail={"code": exc.code, "months": exc.months})
    if isinstance(exc, (FormatError, StatementNotComparableError)):


        log.warning("nl-reconciliations refused the request: %s", kind)
        line, column = refusal_position(exc)
        return HTTPException(status_code=422, detail={"code": exc.code, "line": line, "column": column})
    if isinstance(exc, csv.Error):

        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(
            status_code=422, detail={"code": "statement_unparsable", "line": None, "column": None}
        )
    if isinstance(exc, StatementTooLargeError):
        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(
            status_code=422, detail="this statement has more rows than a comparison accepts"
        )
    if isinstance(exc, DeclaredPaymentMonthError):


        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(
            status_code=422, detail="the statement's payment month does not match its rows"
        )
    if isinstance(exc, OpenPeriodError):
        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=422, detail="the statement's period has not closed yet")
    if isinstance(exc, PaymentMonthError):
        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=422, detail="the statement month is out of range")
    if isinstance(exc, CardNotRegisteredError):


        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(
            status_code=409,
            detail={"code": "card_not_registered", "section_fingerprint": exc.section_fingerprint},
        )
    if isinstance(exc, ComparisonInProgressError):
        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=409, detail="another comparison is already in progress")
    if isinstance(exc, PlanNotUsableError):
        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=409, detail="this reconciliation plan can no longer be used")
    if isinstance(exc, PreviewVersionConflictError):


        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=409, detail={"code": "preview_version_conflict"})
    if isinstance(exc, EffectChangedError):

        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=409, detail={"code": "effect_changed"})
    if isinstance(exc, NotApplicableError):

        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=409, detail={"code": "not_applicable"})
    if isinstance(exc, AlreadyAppliedError):

        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=409, detail={"code": "already_applied"})
    if isinstance(exc, ChangeNotAcceptedError):
        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=422, detail=NOT_ACCEPTABLE)
    if isinstance(exc, TooManyPatchesError):
        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=429, detail="too many changes to this plan")
    if isinstance(exc, TooManyComparisonsError):
        log.warning("nl-reconciliations refused the request: %s", kind)
        return HTTPException(status_code=429, detail="too many comparisons")
    if isinstance(exc, DatabaseConfigurationError):
        log.error("nl-reconciliations failed: %s", kind)
        return HTTPException(status_code=500, detail="the database is not configured")
    if isinstance(exc, CardConfigurationError):
        log.error("nl-reconciliations failed: %s", kind)
        return HTTPException(status_code=500, detail="the card definition is not configured")
    if isinstance(exc, ComparisonFailedError):
        log.error(
            "nl-reconciliations failed: %s stage=%s sqlstate=%s constraint=%s",
            kind, exc.stage, exc.sqlstate, exc.constraint,
        )
        return HTTPException(status_code=500, detail="the statement could not be compared")
    if isinstance(exc, ApplicationFailedError):

        log.error(
            "nl-reconciliations failed: %s stage=%s sqlstate=%s constraint=%s",
            kind, exc.stage, exc.sqlstate, exc.constraint,
        )
        return HTTPException(status_code=500, detail="the plan could not be applied")
    if isinstance(exc, AdditionFailedError):

        log.error(
            "nl-reconciliations failed: %s stage=%s sqlstate=%s constraint=%s",
            kind, exc.stage, exc.sqlstate, exc.constraint,
        )
        return HTTPException(status_code=500, detail="the rows could not be added")

    log.error(
        "nl-reconciliations failed: %s at\n%s",
        kind, "".join(traceback.format_tb(exc.__traceback__)),
    )
    return HTTPException(status_code=500, detail="the statement could not be compared")


def _refuse_application(exc: Exception) -> Exception:
    refusal = _refuse(exc)
    if (
        isinstance(refusal, HTTPException)
        and refusal.status_code == 500
        and not isinstance(exc, (DatabaseConfigurationError, CardConfigurationError))
    ):
        return HTTPException(status_code=500, detail="the plan could not be applied")
    return refusal


def _refuse_additions(exc: Exception) -> Exception:
    refusal = _refuse(exc)
    if (
        isinstance(refusal, HTTPException)
        and refusal.status_code == 500
        and not isinstance(exc, (DatabaseConfigurationError, CardConfigurationError))
    ):
        return HTTPException(status_code=500, detail="the rows could not be added")
    return refusal


def _addition_key(raw: str | None) -> str:
    if raw is None:
        raise HTTPException(status_code=422, detail={"code": "idempotency_key_required"})
    try:
        checked_key(raw)
    except IdempotencyKeyInvalidError:

        failure = HTTPException(status_code=422, detail={"code": "idempotency_key_invalid"})
    else:
        return raw
    raise failure from None


@router.post("", response_model=PlanView)
async def compare_statement(
    request: Request,
    access: AccessContext = Depends(build_group_access_context),
    card_index: SourceCardIndex = Depends(get_source_card_index),
):
    _refuse_unknown_query(request, COMPARE_QUERY)
    body = await _statement_bytes(request)
    try:


        return await run_in_threadpool(compare, body, access=access, card_index=card_index)
    except Exception as exc:
        failure = _refuse(exc)
    raise failure from None


@router.post("/additions", status_code=201)
async def add_reconciliation_rows(
    request: Request,
    access: AccessContext = Depends(build_group_access_context),
    card_index: SourceCardIndex = Depends(get_source_card_index),

    idempotency_key: Annotated[Optional[str], Header(alias="Idempotency-Key")] = None,
):


    _refuse_unknown_query(request, ADDITIONS_QUERY)
    body = await _statement_bytes(request)
    key = _addition_key(idempotency_key)
    try:
        added = await run_in_threadpool(add_statement_rows, body, key=key, access=access, card_index=card_index)
    except (LedgerBusyError, Refusal):

        raise
    except Exception as exc:

        failure = _refuse_additions(exc)
    else:
        return {"added": added}
    raise failure from None


@router.get("/{plan_id}", response_model=PlanView)
def read_reconciliation(
    plan_id: str,
    request: Request,
    access: AccessContext = Depends(build_group_access_context),
    card_index: SourceCardIndex = Depends(get_source_card_index),
):
    _refuse_unknown_query(request, READ_QUERY)
    try:
        return read_plan(plan_id, access=access, card_index=card_index)
    except Exception as exc:
        failure = _refuse(exc)
    raise failure from None


@router.patch("/{plan_id}", response_model=PlanView)
async def change_reconciliation(
    plan_id: str,
    request: Request,
    access: AccessContext = Depends(build_group_access_context),
    card_index: SourceCardIndex = Depends(get_source_card_index),
):
    _refuse_unknown_query(request, READ_QUERY)
    body = await _change_bytes(request)
    try:


        change = PlanChange.model_validate_json(body)
    except ValidationError:
        log.warning("nl-reconciliations refused the request: %s", "ValidationError")
        failure = HTTPException(status_code=422, detail=NOT_ACCEPTABLE)
    else:
        try:
            return await run_in_threadpool(change_plan, plan_id, change, access=access, card_index=card_index)
        except Exception as exc:
            failure = _refuse(exc)
    raise failure from None


@router.post("/{plan_id}/apply", response_model=NlReconciliationResult)
async def apply_reconciliation(
    plan_id: str,
    request: Request,
    access: AccessContext = Depends(build_group_access_context),
    card_index: SourceCardIndex = Depends(get_source_card_index),
):
    _refuse_unknown_query(request, READ_QUERY)
    body = await _change_bytes(request, limit=MAX_APPLICATION_BYTES)
    try:

        application = PlanApplication.model_validate_json(body)
    except ValidationError:
        log.warning("nl-reconciliations refused the request: %s", "ValidationError")
        failure = HTTPException(status_code=422, detail=NOT_ACCEPTABLE)
    else:
        try:
            return await run_in_threadpool(
                apply_reconciliation_plan, plan_id, application, access=access, card_index=card_index)
        except Exception as exc:
            failure = _refuse_application(exc)
    raise failure from None


@router.get("/{plan_id}/result", response_model=NlReconciliationResult)
def read_reconciliation_result(
    plan_id: str,
    request: Request,
    access: AccessContext = Depends(build_group_access_context),
):
    _refuse_unknown_query(request, READ_QUERY)
    try:
        return read_application_result(plan_id, access=access)
    except Exception as exc:
        failure = _refuse_application(exc)
    raise failure from None
