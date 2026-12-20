from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.gzip import GZipMiddleware

from src.domain.refusals import MESSAGES, Refusal
from src.infrastructure.household_write_lock import LedgerBusyError, validate_configuration

from src.modules.ai_chat.router import router as ai_chat_router
from src.modules.auth.router import router as auth_router
from src.modules.card_notices.router import router as card_notice_router
from src.modules.categories.router import router as category_router
from src.modules.group_display_settings.router import router as group_display_settings_router
from src.modules.health.router import router as health_router
from src.modules.advance_transactions.router import router as advance_transaction_router
from src.modules.manual_transactions.router import router as manual_transaction_router
from src.modules.payment_flow.card_index import (
    SourceCardIndexError,
    build_source_card_index,
    finance_platform_root,
)
from src.modules.payment_flow.router import router as payment_flow_router
from src.modules.payment_flow.schedule_router import router as payment_schedule_router
from src.modules.receipts.router import router as receipts_router
from src.modules.transactions.router import router as transactions_router
from src.modules.user_profiles.router import router as user_profile_router
from src.presentation.cache_policy import NoStoreByDefault
from src.presentation.server_errors import SERVER_ERROR
from src.presentation.spa import SPAStaticFiles
from src.modules.nl_statement.router import router as nl_statement_router
from src.modules.nl_reconciliation.router import router as nl_reconciliation_router
from src.security.authentication import auth_middleware
from src.security.body_size import body_size_middleware
from src.security.cors import allowed_cors_origins
from src.security.request_text import validation_error_that_can_always_be_written


validate_configuration()


@asynccontextmanager
async def lifespan(_app: FastAPI):


    build_source_card_index(finance_platform_root())
    yield


logger = logging.getLogger(__name__)

app = FastAPI(title="Finance API", lifespan=lifespan)


app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=6)
app.middleware("http")(auth_middleware)


app.middleware("http")(body_size_middleware)


app.add_exception_handler(RequestValidationError, validation_error_that_can_always_be_written)


@app.exception_handler(LedgerBusyError)
async def ledger_busy(_request, _exc):


    return JSONResponse(
        status_code=409,
        content={"detail": "ほかの更新を処理しています。少し待ってから、もう一度お試しください。", "code": "ledger_busy"},
        headers={"Retry-After": "1"},
    )


@app.exception_handler(Refusal)
async def refused(request, exc: Refusal):


    code = getattr(exc, "code", None)
    text = MESSAGES.get(code) if isinstance(code, str) else None
    tb = exc.__traceback__
    while tb is not None and tb.tb_next is not None:
        tb = tb.tb_next
    where = f"{tb.tb_frame.f_code.co_filename}:{tb.tb_lineno} {tb.tb_frame.f_code.co_name}" if tb is not None else None
    route = request.scope.get("route")
    logger.log(
        logging.INFO if text is not None else logging.ERROR,
        "refused code=%s type=%s at=%s route=%s %s",
        code if text is not None else None,
        type(exc).__name__,
        where,
        getattr(route, "path", None),
        request.method,
    )
    if text is None:
        return JSONResponse(status_code=500, content={"detail": SERVER_ERROR})
    return JSONResponse(status_code=409, content={"detail": text, "code": code})


@app.exception_handler(SourceCardIndexError)
async def card_definitions_unreadable(_request, exc: SourceCardIndexError):


    logger.error(
        "card definitions could not be read: %s: %s (from %s)",
        type(exc).__name__, exc, exc.cause_type or "nothing",
    )
    return JSONResponse(status_code=500, content={"detail": "カードの設定を読み込めませんでした。"})


app.include_router(auth_router)
app.include_router(payment_flow_router)
app.include_router(payment_schedule_router)
app.include_router(advance_transaction_router)
app.include_router(manual_transaction_router)
app.include_router(user_profile_router)
app.include_router(health_router)
app.include_router(ai_chat_router)
app.include_router(category_router)
app.include_router(receipts_router)
app.include_router(transactions_router)


app.include_router(group_display_settings_router)
app.include_router(nl_statement_router)
app.include_router(nl_reconciliation_router)
app.include_router(card_notice_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_cors_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Accept", "Content-Type", "Idempotency-Key", "X-Dev-Auth-Email"],
)


app.add_middleware(NoStoreByDefault)

DASHBOARD_DIR = Path(os.getenv("DASHBOARD_DIST_DIR", "/app/dashboard"))
if (DASHBOARD_DIR / "index.html").exists():
    app.mount("/", SPAStaticFiles(directory=DASHBOARD_DIR, html=True), name="dashboard")
