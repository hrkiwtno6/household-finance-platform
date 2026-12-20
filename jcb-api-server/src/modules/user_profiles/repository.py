from __future__ import annotations

from src.infrastructure.postgres import load_group_user_profile, update_group_user_profile


class UserProfileRepository:
    def __init__(self, conn):
        self._conn = conn

    def load_profile(self, *, current_user_id: str, current_group_id: str | None) -> dict:
        return load_group_user_profile(
            self._conn,
            current_user_id=current_user_id,
            current_group_id=current_group_id,
        )

    def update_profile(
        self,
        *,
        current_user_id: str,
        current_group_id: str | None,
        display_name: str | None,
        group_name: str | None,
        icon_image_base64: str | None,
        update_icon_image_base64: bool,
    ) -> dict:
        return update_group_user_profile(
            self._conn,
            current_user_id=current_user_id,
            current_group_id=current_group_id,
            display_name=display_name,
            group_name=group_name,
            icon_image_base64=icon_image_base64,
            update_icon_image_base64=update_icon_image_base64,
        )
