from __future__ import annotations

import base64
import binascii
import json
import os
import sys
import threading
import time
from typing import Callable

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from starlette.concurrency import run_in_threadpool

from src.infrastructure.bigquery import BigQueryDependencyError

from src.infrastructure.data_backend import DataBackendConfigurationError
from src.infrastructure.postgres import (
    DatabaseConfigurationError,
    load_active_user_by_identity,
    load_user_by_email,
    postgres_autocommit_connection,
)
from src.presentation.server_errors import server_error
from src.security.models import AuthenticatedUser


PUBLIC_PATHS = {
    "/health",
    "/docs",
    "/openapi.json",
    "/redoc",
    "/favicon.ico",
}


AUTH_DATABASE_NOT_CONFIGURED = "Authentication database is not configured"
IAP_CERTS_URL = "https://www.gstatic.com/iap/verify/public_key"


LOCAL_ENVIRONMENTS = {"development", "test", "local"}
IAP_CERTS_CACHE_TTL_SECONDS = 3600

_transport_lock = threading.Lock()
_transport: google_requests.Request | None = None
_certs_lock = threading.Lock()
_certs_cache: dict[str, tuple[float, bytes]] = {}


class _CachedCertsResponse:

    def __init__(self, data: bytes) -> None:
        self.status = 200
        self.data = data
        self.headers: dict[str, str] = {}


def _shared_transport() -> google_requests.Request:
    global _transport
    with _transport_lock:
        if _transport is None:
            _transport = google_requests.Request()
        return _transport


def _cached_certs_request(url: str, method: str = "GET", **kwargs):


    with _certs_lock:
        cached = _certs_cache.get(url)
    if cached is not None and time.monotonic() - cached[0] < IAP_CERTS_CACHE_TTL_SECONDS:
        return _CachedCertsResponse(cached[1])

    response = _shared_transport()(url, method=method, **kwargs)
    if getattr(response, "status", None) == 200:
        with _certs_lock:
            _certs_cache[url] = (time.monotonic(), response.data)
    return response


def _token_key_id(token: str) -> str | None:
    try:
        header_segment = token.split(".")[0]
        padded = header_segment + "=" * (-len(header_segment) % 4)
        header = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
    except (IndexError, ValueError, binascii.Error, UnicodeDecodeError):
        return None
    key_id = header.get("kid")
    return str(key_id) if key_id else None


def _discard_certs_signed_with_unknown_key(token: str) -> None:
    key_id = _token_key_id(token)
    if key_id is None:
        return
    with _certs_lock:
        cached = _certs_cache.get(IAP_CERTS_URL)
        if cached is None:
            return
        try:
            certs = json.loads(cached[1].decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            _certs_cache.pop(IAP_CERTS_URL, None)
            return
        known_key_ids = {str(item.get("kid")) for item in certs["keys"]} if "keys" in certs else set(certs)
        if key_id not in known_key_ids:
            _certs_cache.pop(IAP_CERTS_URL, None)


def _new_iap_auth_log() -> dict[str, bool | str]:
    return {
        "event": "iap_auth_decision",
        "iap_jwt_valid": False,
        "email_present": False,
        "sub_present": False,
        "identity_match": False,
        "active": False,
        "auth_result": False,
    }


def _emit_staging_iap_auth_log(result: dict[str, bool | str]) -> None:
    if os.getenv("APP_ENV", "").strip().lower() != "staging":
        return
    try:
        sys.stdout.write(json.dumps(result, separators=(",", ":")) + "\n")
        sys.stdout.flush()
    except Exception:

        pass


def auth_mode() -> str:
    environment = os.getenv("APP_ENV", "").strip().lower()
    deployed = environment not in LOCAL_ENVIRONMENTS
    configured_mode = os.getenv("AUTH_MODE")
    if configured_mode is None and deployed:
        raise HTTPException(status_code=500, detail="Authentication is not configured")
    mode = (configured_mode or "mock").strip().lower()
    if mode not in {"mock", "local_header", "iap"}:
        raise HTTPException(status_code=500, detail="Authentication is not configured")
    if deployed and mode != "iap":
        raise HTTPException(status_code=500, detail="Authentication is not configured")
    return mode


def is_public_request(request: Request) -> bool:
    if request.method.upper() == "OPTIONS":
        return True
    path = request.url.path
    if path in PUBLIC_PATHS:
        return True
    if path == "/auth/dev-users" and auth_mode() in {"mock", "local_header"}:
        return True
    return False


def _credentials_from_local_header(request: Request) -> tuple[str, str | None]:
    email = request.headers.get("X-Dev-Auth-Email", "").strip().lower()
    if not email:
        raise HTTPException(status_code=401, detail="X-Dev-Auth-Email header is required")
    return email, None


def _credentials_from_iap(
    request: Request,
    auth_log: dict[str, bool | str] | None = None,
) -> tuple[str, str]:
    result = auth_log if auth_log is not None else _new_iap_auth_log()
    token = request.headers.get("x-goog-iap-jwt-assertion")
    if not token:
        raise HTTPException(status_code=401, detail="Invalid IAP JWT")
    expected_audience = os.getenv("IAP_EXPECTED_AUDIENCE", "").strip()
    if not expected_audience:
        raise HTTPException(status_code=500, detail="IAP_EXPECTED_AUDIENCE is not configured")
    _discard_certs_signed_with_unknown_key(token)
    try:
        payload = id_token.verify_token(
            token,
            _cached_certs_request,
            audience=expected_audience,
            certs_url=IAP_CERTS_URL,
        )
    except Exception:
        payload = None
    if payload is None:


        raise HTTPException(status_code=401, detail="Invalid IAP JWT") from None
    if payload.get("iss") != "https://cloud.google.com/iap":
        raise HTTPException(status_code=401, detail="Invalid IAP JWT")
    result["iap_jwt_valid"] = True
    email = str(payload.get("email") or "").strip().lower()
    google_sub = str(payload.get("sub") or "").strip()
    result["email_present"] = bool(email)
    result["sub_present"] = bool(google_sub)
    if not email or not google_sub:
        raise HTTPException(status_code=401, detail="Invalid IAP JWT")
    return email, google_sub


def authenticate_request(request: Request) -> AuthenticatedUser:
    mode = auth_mode()
    auth_log = _new_iap_auth_log()
    try:
        if mode == "iap":
            email, google_sub = _credentials_from_iap(request, auth_log)
        else:
            email, google_sub = _credentials_from_local_header(request)


        with postgres_autocommit_connection() as conn:
            if mode == "iap":
                row = load_active_user_by_identity(conn, email=email, google_sub=google_sub)
                auth_log["identity_match"] = row is not None
                auth_log["active"] = bool(row and row.get("active"))
            else:
                row = load_user_by_email(conn, email)
            if row is None or not row.get("active"):
                raise HTTPException(status_code=403, detail="User is not allowed")
            if mode == "iap":
                auth_log["auth_result"] = True
            return AuthenticatedUser.from_row(row)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="authentication.authenticate_request", detail=AUTH_DATABASE_NOT_CONFIGURED)
    except (BigQueryDependencyError, DataBackendConfigurationError) as exc:
        failure = server_error(exc, operation="authentication.authenticate_request", detail=AUTH_DATABASE_NOT_CONFIGURED)
    finally:
        if mode == "iap":
            _emit_staging_iap_auth_log(auth_log)

    raise failure from None


async def auth_middleware(request: Request, call_next: Callable):
    if is_public_request(request):
        return await call_next(request)
    try:


        request.state.current_user = await run_in_threadpool(authenticate_request, request)
    except HTTPException as exc:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    response = await call_next(request)
    response.headers["X-Authenticated-User"] = request.state.current_user.email
    return response


def current_user(request: Request) -> AuthenticatedUser:
    user = getattr(request.state, "current_user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication is required")
    return user
