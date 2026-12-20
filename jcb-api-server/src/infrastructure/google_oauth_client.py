from __future__ import annotations

import json
import os
import time
from collections.abc import Callable

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

DEFAULT_TOKEN_PATH = os.getenv("TOKEN_PATH")
if not DEFAULT_TOKEN_PATH:
    DEFAULT_TOKEN_PATH = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "data", "token.json")
    )
TOKEN_PATH = DEFAULT_TOKEN_PATH


LOCAL_ENVIRONMENTS = {"development", "test", "local"}


class GoogleOAuthClient:
    def __init__(self, *, token_json: str | None = None, token_path: str | None = None):
        self._token_json = token_json
        self._token_path = token_path or TOKEN_PATH

    def get_credentials(self):
        token_json = self._token_json
        if token_json is None:
            token_json = os.getenv("GMAIL_OAUTH_TOKEN_JSON", "").strip() or None

        persist_refresh = False
        if token_json is not None:
            try:
                token_info = json.loads(token_json)
            except json.JSONDecodeError as exc:
                raise ValueError("GMAIL_OAUTH_TOKEN_JSON is not valid JSON") from exc
            creds = Credentials.from_authorized_user_info(token_info)
        else:
            environment = os.getenv("APP_ENV", "").strip().lower()
            if environment not in LOCAL_ENVIRONMENTS:
                raise RuntimeError(
                    "GMAIL_OAUTH_TOKEN_JSON is required outside a local environment"
                )
            if not os.path.exists(self._token_path):
                raise FileNotFoundError(f"token.json not found at {self._token_path}.")
            creds = Credentials.from_authorized_user_file(self._token_path)
            persist_refresh = True

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                for attempt in range(3):
                    try:
                        creds.refresh(Request())
                        if persist_refresh:
                            with open(self._token_path, "w") as token_file:
                                token_file.write(creds.to_json())
                        break
                    except Exception as exc:
                        if attempt == 2:
                            raise exc
                        time.sleep(2**attempt)
            else:
                raise Exception("Refresh token invalid.")
        return creds


class SecretManagerCredentialLoader:
    def __init__(self, client=None):
        self._client = client

    def load(self, secret_ref: str) -> dict:
        resource_name = self._resource_name(secret_ref)
        client = self._client or self._build_client()
        response = client.access_secret_version(request={"name": resource_name})
        try:
            payload = response.payload.data.decode("utf-8")
            value = json.loads(payload)
        except (AttributeError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError("Gmail OAuth credential secret is invalid") from exc
        if not isinstance(value, dict):
            raise RuntimeError("Gmail OAuth credential secret must contain a JSON object")
        return value

    @staticmethod
    def _resource_name(secret_ref: str) -> str:
        normalized = secret_ref.strip().rstrip("/")
        parts = normalized.split("/")
        if len(parts) == 4 and parts[0] == "projects" and parts[2] == "secrets":
            return f"{normalized}/versions/latest"
        if (
            len(parts) == 6
            and parts[0] == "projects"
            and parts[2] == "secrets"
            and parts[4] == "versions"
            and parts[5]
        ):
            return normalized
        raise ValueError(
            "secret_ref must match projects/{project}/secrets/{secret} "
            "or projects/{project}/secrets/{secret}/versions/{version}"
        )

    @staticmethod
    def _build_client():
        from google.cloud import secretmanager

        return secretmanager.SecretManagerServiceClient()


class SecretManagerGoogleOAuthClient:
    def __init__(
        self,
        secret_ref: str,
        *,
        credential_loader: SecretManagerCredentialLoader | None = None,
        credentials_factory: Callable[[dict], Credentials] | None = None,
    ):
        self._secret_ref = secret_ref
        self._credential_loader = credential_loader or SecretManagerCredentialLoader()
        self._credentials_factory = credentials_factory or Credentials.from_authorized_user_info

    def get_credentials(self):
        authorized_user_info = self._credential_loader.load(self._secret_ref)
        try:
            creds = self._credentials_factory(authorized_user_info)
        except (TypeError, ValueError) as exc:
            raise RuntimeError("Gmail OAuth credential secret is invalid") from exc

        if not creds or not creds.valid:
            if not creds or not creds.expired or not creds.refresh_token:
                raise RuntimeError("Gmail OAuth refresh token is invalid")
            for attempt in range(3):
                try:
                    creds.refresh(Request())
                    break
                except Exception:
                    if attempt == 2:
                        raise
                    time.sleep(2**attempt)
        return creds
