from __future__ import annotations

from fastapi import Depends

from src.security.authentication import current_user
from src.security.models import AuthenticatedUser


def require_authenticated_access(user: AuthenticatedUser = Depends(current_user)) -> AuthenticatedUser:
    return user


def require_active_user(user: AuthenticatedUser = Depends(require_authenticated_access)) -> AuthenticatedUser:
    return user

