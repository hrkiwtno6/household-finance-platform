from __future__ import annotations

from src.infrastructure.postgres import postgres_autocommit_connection
from src.modules.categories.repository import (
    CategoryNotFoundError,
    PostgresCategoryCatalogRepository,
)
from src.security.models import AccessContext


class CategoryGroupMissingError(PermissionError):
    pass


class CategoryKeyRequiredError(Exception):
    pass


class CategoryService:


    def __init__(
        self,
        *,
        connection_factory=postgres_autocommit_connection,
        repository_factory=PostgresCategoryCatalogRepository,
    ):
        self._connection_factory = connection_factory
        self._repository_factory = repository_factory

    def _group_id(self, access: AccessContext) -> str:
        group_id = (access.group_id or "").strip()
        if not group_id:
            raise CategoryGroupMissingError("the request carries no group")
        return group_id

    def list_categories(self, access: AccessContext) -> list[dict]:
        group_id = self._group_id(access)
        with self._connection_factory() as conn:
            return self._repository_factory(conn).list_all(group_id=group_id)

    def create_category(self, payload: dict, access: AccessContext) -> dict:
        group_id = self._group_id(access)
        key = str(payload.get("key") or "").strip()
        if not key:
            raise CategoryKeyRequiredError("category key is required")
        with self._connection_factory() as conn:
            return self._repository_factory(conn).create(
                group_id=group_id,
                key=key,
                label=(payload.get("label") or key).strip(),
                emoji=payload.get("emoji") or "",
                cashflow_group=payload.get("cashflow_group") or "variable_expense",
                active=bool(payload.get("active", True)),
            )

    def update_category(self, category_key: str, payload: dict, access: AccessContext) -> dict:
        group_id = self._group_id(access)
        with self._connection_factory() as conn:
            return self._repository_factory(conn).update(
                group_id=group_id,
                key=category_key,
                label=payload.get("label"),
                emoji=payload.get("emoji"),
                cashflow_group=payload.get("cashflow_group"),
                active=payload.get("active"),
            )

    def delete_category(self, category_key: str, access: AccessContext) -> None:
        group_id = self._group_id(access)
        with self._connection_factory() as conn:
            self._repository_factory(conn).delete(group_id=group_id, key=category_key)


__all__ = [
    "CategoryGroupMissingError",
    "CategoryNotFoundError",
    "CategoryService",
]
