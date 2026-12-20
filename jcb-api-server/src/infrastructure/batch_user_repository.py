from __future__ import annotations

from src.infrastructure.batch_owner import BatchOwnerError, resolve_batch_owner
from src.infrastructure.postgres import (
    load_active_batch_gmail_targets,
    load_active_batch_user,
    postgres_connection,
)


class BatchUserNotFoundError(LookupError):
    pass


class GmailCredentialNotConfiguredError(RuntimeError):
    pass


class BatchCardConfigurationNotFoundError(RuntimeError):
    pass


class BatchUserRepository:
    def __init__(self, connection_factory=postgres_connection):
        self._connection_factory = connection_factory

    def get_by_email(self, email: str) -> dict:


        with self._connection_factory() as conn:
            try:
                owner = resolve_batch_owner(conn, email)
            except BatchOwnerError as exc:
                raise BatchUserNotFoundError(str(exc)) from exc
            gmail_targets = load_active_batch_gmail_targets(conn, user_id=owner["user_id"])
        return self._configured(owner, gmail_targets)

    def get(self, user_id: str) -> dict:
        normalized_user_id = user_id.strip()
        if not normalized_user_id:
            raise ValueError("user_id is required")

        with self._connection_factory() as conn:
            user = load_active_batch_user(conn, user_id=normalized_user_id)
            gmail_targets = (
                load_active_batch_gmail_targets(conn, user_id=normalized_user_id)
                if user is not None
                else []
            )

        if user is None:
            raise BatchUserNotFoundError(f"active batch user not found: {normalized_user_id}")
        return self._configured(user, gmail_targets)

    @staticmethod
    def _configured(user: dict, gmail_targets: list[dict]) -> dict:
        user_id = user["user_id"]
        secret_ref = str(user.get("gmail_credential_secret_ref") or "").strip()
        if not secret_ref:
            raise GmailCredentialNotConfiguredError(
                f"Gmail credential is not configured for user: {user_id}"
            )
        if not gmail_targets:
            raise BatchCardConfigurationNotFoundError(
                f"active credit card configuration not found for user: {user_id}"
            )

        return {
            **user,
            "gmail_credential_secret_ref": secret_ref,
            "gmail_targets": gmail_targets,
        }
