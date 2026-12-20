

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse


GUARDED_PREFIXES = ("/nl-statements",)
MAX_BYTES = 4 * 1024 * 1024


PROFILE_PATH = "/users/me/profile"
PROFILE_MAX_BYTES = 128 * 1024


CARD_NOTICE_PATH = "/card-notices"
CARD_NOTICE_MAX_BYTES = 16 * 1024


def _limit_for(path: str) -> tuple[int, str] | None:
    if path.startswith(GUARDED_PREFIXES):
        return MAX_BYTES, "the statement is larger than this accepts"
    if path == PROFILE_PATH:
        return PROFILE_MAX_BYTES, "the profile is larger than this accepts"
    if path == CARD_NOTICE_PATH:
        return CARD_NOTICE_MAX_BYTES, "the notice is larger than this accepts"
    return None


async def body_size_middleware(request: Request, call_next):
    limit = _limit_for(request.url.path)
    if limit is not None:
        max_bytes, refusal = limit
        declared = request.headers.get("content-length")
        if declared is not None:
            try:
                if int(declared) > max_bytes:
                    return JSONResponse(status_code=413, content={"detail": refusal})
            except ValueError:
                return JSONResponse(status_code=400, content={"detail": "malformed Content-Length"})
    return await call_next(request)
