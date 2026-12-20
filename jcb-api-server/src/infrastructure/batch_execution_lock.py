from __future__ import annotations

from contextlib import contextmanager

from src.infrastructure.postgres import postgres_connection


class BatchAlreadyRunningError(RuntimeError):
    pass


class BatchExecutionLockRepository:

    LOCK_NAMESPACE = "gmail-batch-user:"

    def __init__(self, connection_factory=postgres_connection):
        self._connection_factory = connection_factory

    @contextmanager
    def acquire(self, user_id: str):
        normalized_user_id = user_id.strip()
        if not normalized_user_id:
            raise ValueError("user_id is required")

        lock_name = f"{self.LOCK_NAMESPACE}{normalized_user_id}"
        with self._connection_factory() as connection:
            cursor = connection.cursor()
            cursor.execute(
                "SELECT pg_try_advisory_lock(hashtextextended(%s, 0))",
                (lock_name,),
            )
            acquired = bool(cursor.fetchone()[0])
            if not acquired:
                raise BatchAlreadyRunningError(
                    f"Gmail batch is already running for user: {normalized_user_id}"
                )
            try:
                yield
            finally:
                cursor.execute(
                    "SELECT pg_advisory_unlock(hashtextextended(%s, 0))",
                    (lock_name,),
                )
