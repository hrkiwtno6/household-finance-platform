from __future__ import annotations

from contextlib import contextmanager

from src.infrastructure.postgres import postgres_connection
from src.modules.user_profiles.repository import UserProfileRepository
from src.security.models import AccessContext


class UserProfileService:
    def __init__(self, *, connection_factory=postgres_connection, repository_factory=UserProfileRepository):
        self._connection_factory = connection_factory
        self._repository_factory = repository_factory

    def get_profile(self, access: AccessContext) -> dict:
        with self._repository_context() as repository:
            return repository.load_profile(
                current_user_id=access.user_id,
                current_group_id=access.group_id,
            )

    def update_profile(self, access: AccessContext, changes: dict) -> dict:
        with self._repository_context() as repository:
            return repository.update_profile(
                current_user_id=access.user_id,
                current_group_id=access.group_id,
                display_name=changes.get("display_name"),
                group_name=changes.get("group_name"),
                icon_image_base64=changes["icon_image_base64"] if "icon_image_base64" in changes else None,
                update_icon_image_base64="icon_image_base64" in changes,
            )

    @contextmanager
    def _repository_context(self):
        with self._connection_factory() as conn:
            yield self._repository_factory(conn)
