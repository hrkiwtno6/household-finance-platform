from __future__ import annotations

from contextlib import contextmanager

from src.infrastructure.postgres import (
    list_active_users,
    load_user_avatar,
    postgres_autocommit_connection,
    postgres_connection,
)
from src.security.authentication import auth_mode

NOT_FOUND = "Not found"


class DevUsersUnavailableError(LookupError):
    pass


class AuthService:
    def __init__(self, *, connection_factory=postgres_connection, read_connection_factory=postgres_autocommit_connection):
        self._connection_factory = connection_factory
        self._read_connection_factory = read_connection_factory

    def get_avatar(self, user_id: str) -> str | None:

        with self._read_connection_factory() as conn:
            return load_user_avatar(conn, user_id=user_id)

    def get_dev_users(self) -> list[dict]:
        if auth_mode() not in {"mock", "local_header"}:
            raise DevUsersUnavailableError(NOT_FOUND)
        with self._connection_context() as conn:
            return list_active_users(conn)

    @contextmanager
    def _connection_context(self):
        with self._connection_factory() as conn:
            yield conn
