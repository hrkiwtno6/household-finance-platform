

from __future__ import annotations

import csv
import logging
import traceback

import anyio
import anyio.to_thread
from fastapi import APIRouter, Depends, HTTPException, Request

from src.modules.nl_statement.schemas import NlFormatCheckResult
from src.modules.nl_statement.parser import MixedMonthsError, refusal_position
from src.modules.nl_statement.service import (
    FormatError,
    format_check,
    row_check_summary,
    validate_checked,
)
from src.security.dependencies import build_group_access_context
from src.security.models import AccessContext
from src.security.request_text import StorableTextRoute

router = APIRouter(route_class=StorableTextRoute, prefix="/nl-statements", tags=["nl-statements"])


log = logging.getLogger(__name__)

OCTET_STREAM = "application/octet-stream"
MAX_BYTES = 4 * 1024 * 1024


_FORMAT_CHECK_LIMITER = anyio.CapacityLimiter(1)


async def _statement_bytes(request: Request) -> bytes:
    if request.headers.get("content-type", "").split(";")[0].strip() != OCTET_STREAM:
        raise HTTPException(status_code=415, detail=f"send the statement as {OCTET_STREAM}")
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BYTES:
            raise HTTPException(status_code=413, detail="the statement is larger than this accepts")
    return body


def _refuse(exc: Exception) -> Exception:


    kind = type(exc).__name__
    if isinstance(exc, (FormatError, csv.Error)):


        log.warning("nl-statements refused the request: %s", kind)
    if isinstance(exc, MixedMonthsError):


        return HTTPException(status_code=422, detail={"code": exc.code, "months": exc.months})
    if isinstance(exc, FormatError):


        line, column = refusal_position(exc)
        return HTTPException(status_code=422, detail={"code": exc.code, "line": line, "column": column})
    if isinstance(exc, csv.Error):

        return HTTPException(
            status_code=422, detail={"code": "statement_unparsable", "line": None, "column": None}
        )


    log.error("nl-statements failed: %s at\n%s", kind, "".join(traceback.format_tb(exc.__traceback__)))
    return HTTPException(status_code=500, detail="the statement could not be taken in")


def _checked_with_rows(body: bytes):


    checked = format_check(body)
    checks = [[name, value] for name, value in checked.checks]


    checks.append(["行の検証", row_check_summary(validate_checked(checked))])
    return checked, checks


@router.post("/format", response_model=NlFormatCheckResult)
async def check_format(
    request: Request,
    access: AccessContext = Depends(build_group_access_context),
):
    body = await _statement_bytes(request)
    try:


        checked, checks = await anyio.to_thread.run_sync(
            _checked_with_rows, body, limiter=_FORMAT_CHECK_LIMITER
        )
    except Exception as exc:

        failure = _refuse(exc)
    else:
        return NlFormatCheckResult(

            upload_id="",
            encoding=checked.encoding,
            byte_count=checked.byte_count,
            row_count=checked.row_count,
            excluded_lines=checked.excluded_lines,

            card_holder=checked.card_info.holder if checked.card_info else "",
            card_name=checked.card_info.card_name if checked.card_info else "",
            checks=checks,
        )
    raise failure from None
