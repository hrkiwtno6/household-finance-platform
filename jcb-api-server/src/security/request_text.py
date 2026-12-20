

from __future__ import annotations

import logging
from typing import Any, Callable

from fastapi import Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException


from src.domain.storable_text import carries_unstorable_text

logger = logging.getLogger(__name__)

UNSTORABLE_TEXT = {
    "detail": "保存できない文字が含まれています。入力を確かめて、もう一度お試しください。",
    "code": "invalid_text",
}
UNREADABLE_REQUEST = {
    "detail": "入力を読み取れませんでした。入力を確かめて、もう一度お試しください。",
    "code": "invalid_request",
}
INVALID_AVATAR = {
    "detail": "アイコン画像は 64 KB 以下の JPEG・PNG・WebP にしてください。",
    "code": "invalid_avatar",
}


class _UnstorableText(HTTPException):

    def __init__(self) -> None:
        super().__init__(status_code=422, detail=UNSTORABLE_TEXT["detail"])


class _StorableTextRequest(Request):
    async def json(self) -> Any:
        parsed = await super().json()
        if carries_unstorable_text(parsed):
            raise _UnstorableText()
        return parsed


class StorableTextRoute(APIRoute):
    def get_route_handler(self) -> Callable:
        handler = super().get_route_handler()
        route = self.path

        async def refusing_unstorable_text(request: Request):
            if carries_unstorable_text(list(request.path_params.values())):
                found_in = "path"
            elif carries_unstorable_text(request.query_params.multi_items()):
                found_in = "query"
            else:
                try:
                    return await handler(_StorableTextRequest(request.scope, request.receive))
                except _UnstorableText:
                    found_in = "body"


            logger.warning("refused text that cannot be stored: route=%s in=%s", route, found_in)
            return JSONResponse(status_code=422, content=UNSTORABLE_TEXT)

        return refusing_unstorable_text


async def validation_error_that_can_always_be_written(request: Request, error: RequestValidationError):


    if any(tuple(item.get("loc", ()))[-1:] == ("icon_image_base64",) for item in error.errors()):
        return JSONResponse(status_code=422, content=INVALID_AVATAR)
    try:
        return await request_validation_exception_handler(request, error)
    except (ValueError, RecursionError) as unwritable:


        route = getattr(request.scope.get("route"), "path", None)
        kinds = ",".join(sorted({str(item.get("type")) for item in error.errors()}))
        logger.warning(
            "answered a validation error whose input cannot be written: route=%s why=%s errors=%s",
            route, type(unwritable).__name__, kinds,
        )
        return JSONResponse(status_code=422, content=UNREADABLE_REQUEST)
