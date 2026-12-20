

from __future__ import annotations

import logging
import re
import traceback
from typing import Any

from fastapi import HTTPException

logger = logging.getLogger(__name__)

SERVER_ERROR = "サーバーで処理できませんでした。時間をおいて、もう一度お試しください。"


DATABASE_NOT_CONFIGURED = "the database is not configured"


CHAIN_FOLLOWED = 5


FRAMES_KEPT = 30


_NAME = re.compile(r"[A-Za-z0-9_]{1,63}")


def _name(value: object) -> str | None:
    return value if isinstance(value, str) and _NAME.fullmatch(value) else None


def _names(error: BaseException) -> tuple[str | None, ...]:
    try:
        diagnostics = getattr(error, "diag", None)
        return (
            _name(getattr(error, "pgcode", None)),
            _name(getattr(diagnostics, "constraint_name", None)),
            _name(getattr(diagnostics, "table_name", None)),
            _name(getattr(diagnostics, "column_name", None)),
        )
    except Exception:
        return (None, None, None, None)


def _frames(error: BaseException) -> str:
    frames = traceback.format_tb(error.__traceback__, limit=-(FRAMES_KEPT + 1))
    if len(frames) > FRAMES_KEPT:
        frames = ["  (earlier frames not shown)\n", *frames[1:]]
    return "".join(frames)


def _located(error: BaseException) -> str:
    return "%s sqlstate=%s constraint=%s table=%s column=%s at\n%s" % (type(error).__name__, *_names(error), _frames(error))


def _behind(error: BaseException) -> tuple[str, BaseException] | None:
    if error.__cause__ is not None:
        return "caused by", error.__cause__
    if error.__context__ is not None and not error.__suppress_context__:
        return "raised while handling", error.__context__
    return None


def server_error(
    error: BaseException, *, operation: str, status_code: int = 500, detail: Any = SERVER_ERROR,
) -> HTTPException:
    parts = [_located(error)]
    seen = {id(error)}
    for _ in range(CHAIN_FOLLOWED):
        behind = _behind(error)
        if behind is None or id(behind[1]) in seen:
            break
        relation, error = behind
        seen.add(id(error))
        parts.append(f"{relation} {_located(error)}")
    else:
        behind = _behind(error)
        if behind is not None and id(behind[1]) not in seen:
            parts.append("further causes not followed\n")
    logger.error("%s failed: %s", operation, "".join(parts))
    return HTTPException(status_code=status_code, detail=detail)
