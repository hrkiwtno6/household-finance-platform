from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from src.domain.refusals import Refusal
from src.infrastructure.household_write_lock import LedgerBusyError
from src.infrastructure.postgres import DatabaseConfigurationError
from src.modules.group_display_settings.repository import GroupDisplaySettingsNotFoundError
from src.modules.group_display_settings.schemas import (
    GroupDisplaySettingsItem,
    GroupDisplaySettingsPatchRequest,
)
from src.modules.group_display_settings.service import (
    DISPLAY_SETTING_FORBIDDEN,
    UNKNOWN_ACTION,
    DisplaySettingsForbiddenError,
    GroupDisplaySettingsService,
    UnknownGrantActionError,
)
from src.presentation.server_errors import DATABASE_NOT_CONFIGURED, server_error
from src.security.dependencies import build_group_access_context
from src.security.models import AccessContext
from src.security.request_text import StorableTextRoute


router = APIRouter(route_class=StorableTextRoute, prefix="/groups/me/display-settings", tags=["group-display-settings"])


def get_group_display_settings_service():
    return GroupDisplaySettingsService()


@router.get("", response_model=GroupDisplaySettingsItem)
def get_display_settings(
    access: AccessContext = Depends(build_group_access_context),
    service: GroupDisplaySettingsService = Depends(get_group_display_settings_service),
):
    try:
        return service.describe(access)
    except GroupDisplaySettingsNotFoundError as exc:
        failure = server_error(exc, operation="group_display_settings.get_display_settings")
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="group_display_settings.get_display_settings", detail=DATABASE_NOT_CONFIGURED)
    raise failure from None


@router.patch("", response_model=GroupDisplaySettingsItem)
def patch_display_settings(
    payload: GroupDisplaySettingsPatchRequest,
    access: AccessContext = Depends(build_group_access_context),
    service: GroupDisplaySettingsService = Depends(get_group_display_settings_service),
):
    try:
        return service.set_show_shared(access, payload.show_shared)
    except GroupDisplaySettingsNotFoundError as exc:
        failure = server_error(exc, operation="group_display_settings.patch_display_settings")
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="group_display_settings.patch_display_settings", detail=DATABASE_NOT_CONFIGURED)
    raise failure from None


@router.post("/personal-ledger/{target_user_id}/{action}", response_model=GroupDisplaySettingsItem)
def act_on_personal_ledger_grant(
    target_user_id: str,
    action: str,
    access: AccessContext = Depends(build_group_access_context),
    service: GroupDisplaySettingsService = Depends(get_group_display_settings_service),
):


    try:
        return service.act_on_personal_ledger_grant(access, target_user_id, action)

    except UnknownGrantActionError:
        failure = HTTPException(status_code=400, detail=UNKNOWN_ACTION)
    except DisplaySettingsForbiddenError:
        failure = HTTPException(status_code=403, detail=DISPLAY_SETTING_FORBIDDEN)
    except (LedgerBusyError, Refusal):


        raise
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="group_display_settings.act_on_personal_ledger_grant", detail=DATABASE_NOT_CONFIGURED)
    except Exception as exc:

        failure = server_error(exc, operation="group_display_settings.act_on_personal_ledger_grant")
    raise failure from None
