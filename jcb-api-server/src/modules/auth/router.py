from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException

from src.infrastructure.postgres import DatabaseConfigurationError
from src.modules.auth.service import NOT_FOUND, AuthService, DevUsersUnavailableError
from src.modules.auth.schemas import AuthenticatedUserItem, DevAuthUserItem
from src.presentation.server_errors import DATABASE_NOT_CONFIGURED, server_error
from src.security.authentication import current_user
from src.security.models import AuthenticatedUser
from src.security.request_text import StorableTextRoute

router = APIRouter(route_class=StorableTextRoute, prefix="/auth", tags=["auth"])


def get_auth_service():
    return AuthService()


@router.get("/me", response_model=AuthenticatedUserItem)
def get_authenticated_user(
    user: AuthenticatedUser = Depends(current_user),
    service: AuthService = Depends(get_auth_service),
):
    try:
        avatar = service.get_avatar(user.user_id)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="auth.get_authenticated_user", detail=DATABASE_NOT_CONFIGURED)
    else:
        return AuthenticatedUserItem(
            user_id=user.user_id,
            email=user.email,
            google_sub=user.google_sub,
            group_id=user.group_id,
            display_name=user.display_name,
            avatar_image_base64=avatar,
        )
    raise failure from None


@router.get("/dev-users", response_model=List[DevAuthUserItem])
def get_dev_auth_users(service: AuthService = Depends(get_auth_service)):
    try:
        return [
            DevAuthUserItem(
                user_id=row["user_id"],
                email=row["email"],
                group_id=row.get("group_id"),
                display_name=row["display_name"],
            )
            for row in service.get_dev_users()
        ]
    except DevUsersUnavailableError:

        failure = HTTPException(status_code=404, detail=NOT_FOUND)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="auth.get_dev_auth_users", detail=DATABASE_NOT_CONFIGURED)
    except Exception as exc:
        failure = server_error(exc, operation="auth.get_dev_auth_users")
    raise failure from None
