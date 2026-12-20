from __future__ import annotations

from fastapi import APIRouter, Depends

from src.infrastructure.postgres import DatabaseConfigurationError
from src.modules.user_profiles.service import UserProfileService
from src.modules.user_profiles.schemas import UserProfileItem, UserProfilePatchRequest
from src.presentation.server_errors import DATABASE_NOT_CONFIGURED, server_error
from src.security.dependencies import build_access_context
from src.security.models import AccessContext
from src.security.request_text import StorableTextRoute

router = APIRouter(route_class=StorableTextRoute, tags=["users"])


def get_user_profile_service():
    return UserProfileService()


@router.get("/users/me/profile", response_model=UserProfileItem)
def get_user_profile(
    access: AccessContext = Depends(build_access_context),
    service: UserProfileService = Depends(get_user_profile_service),
):
    try:
        return service.get_profile(access)
    except DatabaseConfigurationError as e:
        failure = server_error(e, operation="user_profiles.get_user_profile", detail=DATABASE_NOT_CONFIGURED)
    except Exception as e:
        failure = server_error(e, operation="user_profiles.get_user_profile")
    raise failure from None


@router.patch("/users/me/profile", response_model=UserProfileItem)
def patch_user_profile(
    payload: UserProfilePatchRequest,
    access: AccessContext = Depends(build_access_context),
    service: UserProfileService = Depends(get_user_profile_service),
):
    changes = payload.model_dump(exclude_unset=True)
    try:
        return service.update_profile(access, changes)
    except DatabaseConfigurationError as e:
        failure = server_error(e, operation="user_profiles.patch_user_profile", detail=DATABASE_NOT_CONFIGURED)
    except Exception as e:
        failure = server_error(e, operation="user_profiles.patch_user_profile")
    raise failure from None
