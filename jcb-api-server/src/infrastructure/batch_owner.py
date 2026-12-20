

from __future__ import annotations

from src.infrastructure.postgres import load_active_user_by_email


class BatchOwnerError(ValueError):
    pass


def normalize_email(email: str | None) -> str:
    normalized = (email or "").strip().lower()
    if not normalized or "@" not in normalized:
        raise BatchOwnerError(f"an email address is required, got {email!r}")
    return normalized


def resolve_batch_owner(conn, email: str | None) -> dict:
    normalized = normalize_email(email)
    user = load_active_user_by_email(conn, normalized)
    if user is None:
        raise BatchOwnerError(f"no active user is registered for {normalized}")
    if not user.get("group_id"):
        raise BatchOwnerError(f"{normalized} belongs to no group; every row needs one")
    return {
        "user_id": user["user_id"],
        "group_id": user["group_id"],
        "email": user["email"],
        "gmail_credential_secret_ref": user.get("gmail_credential_secret_ref"),
    }
