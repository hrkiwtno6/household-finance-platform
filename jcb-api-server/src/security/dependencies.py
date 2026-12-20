from __future__ import annotations

from fastapi import Depends

from src.security.access_context import build_access_context
from src.security.authorization_additional import require_group_membership
from src.security.authorization_base import require_active_user
from src.security.models import AccessContext


def build_group_access_context(user=Depends(require_group_membership)) -> AccessContext:
    return build_access_context(user)


__all__ = [
    "build_access_context",
    "build_group_access_context",
    "require_active_user",
]
