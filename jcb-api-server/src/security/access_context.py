from __future__ import annotations

from fastapi import Depends, HTTPException

from src.modules.group_display_settings.repository import GroupDisplaySettingsNotFoundError
from src.modules.group_display_settings.service import GroupDisplaySettingsService
from src.presentation.server_errors import server_error
from src.security.authorization_base import require_active_user
from src.security.models import AccessContext, AccessScope, AuthenticatedUser


def group_display_settings_service() -> GroupDisplaySettingsService:


    return GroupDisplaySettingsService()


def build_access_context(user: AuthenticatedUser = Depends(require_active_user)) -> AccessContext:


    if not user.group_id:
        raise HTTPException(status_code=403, detail="Group membership is required")


    try:
        state = group_display_settings_service().load_state(
            group_id=user.group_id,
            current_user_id=user.user_id,
        )
    except GroupDisplaySettingsNotFoundError as exc:
        failure = server_error(exc, operation="security.build_access_context")
    else:
        return AccessContext(
            user_id=user.user_id,
            group_id=user.group_id,
            email=user.email,
            display_name=user.display_name,
            display=state.settings,


            readable_personal_user_ids=state.readable_personal_user_ids,
        )
    raise failure from None


def build_repository_scope(access: AccessContext) -> AccessScope:
    return access.to_scope()


def build_partner_repository_scope(access: AccessContext, target_user_id: str) -> AccessScope:
    return access.to_partner_scope(target_user_id)
