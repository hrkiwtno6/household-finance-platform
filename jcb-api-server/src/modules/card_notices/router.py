

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from src.domain.refusals import Refusal
from src.domain.storable_text import carries_unstorable_text
from src.infrastructure.household_write_lock import LedgerBusyError
from src.infrastructure.postgres import DatabaseConfigurationError
from src.modules.card_notices.schemas import CardNotice
from src.modules.card_notices.service import NoticeRefused, record_notice
from src.modules.payment_flow.card_index import SourceCardIndex, get_source_card_index
from src.presentation.server_errors import DATABASE_NOT_CONFIGURED, server_error
from src.security.body_size import CARD_NOTICE_MAX_BYTES
from src.security.dependencies import build_group_access_context
from src.security.models import AccessContext
from src.security.request_text import UNSTORABLE_TEXT, StorableTextRoute

router = APIRouter(prefix="/card-notices", route_class=StorableTextRoute, tags=["card-notices"])

log = logging.getLogger(__name__)

JSON = "application/json"


MAX_BYTES = CARD_NOTICE_MAX_BYTES
NOTICE_QUERY: frozenset[str] = frozenset()


def _refuse_unknown_query(request: Request, allowed: frozenset[str]) -> None:
    if set(request.query_params.keys()) - allowed:
        raise HTTPException(status_code=422, detail="unknown query parameter")


def _refuse_a_browser(request: Request) -> None:
    if request.headers.get("origin") is not None:
        log.warning("card-notices refused the request: browser_origin_refused")
        raise HTTPException(status_code=403, detail={"code": "browser_origin_refused"})


async def _notice_bytes(request: Request) -> bytes:
    if request.headers.get("content-type", "").split(";")[0].strip() != JSON:
        raise HTTPException(status_code=415, detail=f"send the notice as {JSON}")
    too_large = HTTPException(status_code=413, detail="the notice is larger than this accepts")
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            oversized = int(declared) > MAX_BYTES
        except ValueError:


            oversized = False
        if oversized:
            raise too_large
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BYTES:
            raise too_large
    return bytes(body)


def _invalid() -> HTTPException:
    log.warning("card-notices refused the request: notice_invalid")
    return HTTPException(status_code=422, detail={"code": "notice_invalid"})


def _refuse(exc: Exception) -> Exception:
    if isinstance(exc, (LedgerBusyError, Refusal)):


        return exc
    if isinstance(exc, NoticeRefused):

        log.warning("card-notices refused the notice: %s", exc.code)
        if exc.code == "too_many_notices":
            return HTTPException(status_code=429, detail={"code": "too_many_notices"})
        if exc.code == "posted_at_out_of_range":
            return HTTPException(status_code=422, detail={"code": "posted_at_out_of_range"})
        if exc.code == "package_not_accepted":
            return HTTPException(status_code=422, detail={"code": "package_not_accepted"})
        if exc.code == "notice_not_accepted":
            return HTTPException(status_code=422, detail={"code": "notice_not_accepted"})
        if exc.code == "card_not_held":
            return HTTPException(status_code=422, detail={"code": "card_not_held"})
        if exc.code == "notice_unparsable":
            return HTTPException(status_code=422, detail={"code": "notice_unparsable"})

    if isinstance(exc, DatabaseConfigurationError):
        return server_error(exc, operation="card_notices.record_card_notice", detail=DATABASE_NOT_CONFIGURED)
    return server_error(exc, operation="card_notices.record_card_notice")


@router.post("", status_code=201)
async def record_card_notice(
    request: Request,
    access: AccessContext = Depends(build_group_access_context),
    card_index: SourceCardIndex = Depends(get_source_card_index),
):
    _refuse_unknown_query(request, NOTICE_QUERY)
    _refuse_a_browser(request)
    raw = await _notice_bytes(request)


    parsed: object = None
    invalid: HTTPException | None = None
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):


        invalid = _invalid()
    if invalid is not None:
        raise invalid from None
    if carries_unstorable_text(parsed):
        log.warning("refused text that cannot be stored: route=/card-notices in=body")
        return JSONResponse(status_code=422, content=UNSTORABLE_TEXT)
    notice: CardNotice | None
    try:
        notice = CardNotice.model_validate(parsed)
    except ValidationError:
        notice = None
    if notice is None:
        raise _invalid() from None
    try:
        recorded = await run_in_threadpool(record_notice, notice, access=access, card_index=card_index)
    except (LedgerBusyError, Refusal):
        raise
    except Exception as exc:

        failure = _refuse(exc)
    else:
        if recorded.duplicate:
            return JSONResponse(status_code=200, content={"status": "duplicate"})
        return JSONResponse(status_code=201, content={"status": "recorded", "rows": recorded.rows})
    raise failure from None
