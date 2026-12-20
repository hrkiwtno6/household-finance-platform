from __future__ import annotations

import os
import threading
from contextlib import contextmanager

import psycopg2
from psycopg2.pool import ThreadedConnectionPool

from src.infrastructure.household_write_lock import LedgerBusyError, is_busy
from src.security.avatar_image import bounded_avatar, readable


class DatabaseConfigurationError(RuntimeError):
    pass


class ConnectionPoolTimeoutError(RuntimeError):
    pass


DEFAULT_USER_PROFILE = {
    "display_name": "自分",
    "group_name": "Unknown",
    "user_name": "自分",
    "icon_image_base64": None,
    "user_icon_image_base64": None,
    "updated_at": None,
}

_connection_pool: ThreadedConnectionPool | None = None
_connection_pool_url: str | None = None


_connection_slots: threading.BoundedSemaphore | None = None
_connection_slots_lock = threading.Lock()

DEFAULT_ACQUIRE_TIMEOUT_SECONDS = 30.0


def get_db_url() -> str:
    db_url = os.getenv("DB_URL")
    if not db_url:
        raise DatabaseConfigurationError("DB_URL is not configured")
    return db_url


def _pool_size(name: str, default: int) -> int:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise DatabaseConfigurationError(f"{name} must be an integer") from exc
    if value <= 0:
        raise DatabaseConfigurationError(f"{name} must be greater than 0")
    return value


def _acquire_timeout_seconds() -> float:
    raw_value = os.getenv("DB_POOL_ACQUIRE_TIMEOUT_SECONDS")
    if raw_value is None:
        return DEFAULT_ACQUIRE_TIMEOUT_SECONDS
    try:
        value = float(raw_value)
    except ValueError as exc:
        raise DatabaseConfigurationError("DB_POOL_ACQUIRE_TIMEOUT_SECONDS must be a number") from exc
    if value <= 0:
        raise DatabaseConfigurationError("DB_POOL_ACQUIRE_TIMEOUT_SECONDS must be greater than 0")
    return value


def get_connection_pool() -> ThreadedConnectionPool:
    global _connection_pool, _connection_pool_url, _connection_slots

    db_url = get_db_url()
    if _connection_pool is not None and _connection_pool_url == db_url:
        return _connection_pool

    min_connections = _pool_size("DB_POOL_MIN_CONNECTIONS", 1)
    max_connections = _pool_size("DB_POOL_MAX_CONNECTIONS", 8)
    if min_connections > max_connections:
        raise DatabaseConfigurationError("DB_POOL_MIN_CONNECTIONS must be less than or equal to DB_POOL_MAX_CONNECTIONS")

    with _connection_slots_lock:
        if _connection_pool is not None and _connection_pool_url == db_url:
            return _connection_pool
        if _connection_pool is not None:
            _connection_pool.closeall()

        _connection_pool = ThreadedConnectionPool(min_connections, max_connections, db_url)
        _connection_pool_url = db_url
        _connection_slots = threading.BoundedSemaphore(max_connections)
        return _connection_pool


def _acquire_connection_slot(timeout_seconds: float) -> threading.BoundedSemaphore:
    slots = _connection_slots
    if slots is None:
        raise DatabaseConfigurationError("Connection pool is not initialised")
    if not slots.acquire(timeout=timeout_seconds):
        raise ConnectionPoolTimeoutError(
            f"No database connection became available within {timeout_seconds:g} seconds"
        )
    return slots


@contextmanager
def postgres_connection():
    pool = get_connection_pool()
    slots = _acquire_connection_slot(_acquire_timeout_seconds())
    try:
        conn = pool.getconn()
    except Exception:
        slots.release()
        raise
    try:
        yield conn
    except Exception as exc:
        if not conn.closed:
            conn.rollback()
        if is_busy(exc):


            try:
                raise LedgerBusyError() from None
            except LedgerBusyError as raised:
                raised.__context__ = None
                raise
        raise
    finally:
        try:
            if conn.closed:
                pool.putconn(conn, close=True)
            else:


                try:
                    if conn.autocommit:
                        conn.autocommit = False
                except Exception:


                    pool.putconn(conn, close=True)
                    raise
                pool.putconn(conn)
        finally:
            slots.release()


@contextmanager
def postgres_autocommit_connection():


    with postgres_connection() as conn:
        conn.autocommit = True
        try:
            yield conn
        finally:


            if not conn.closed:
                conn.autocommit = False


def _to_user(row) -> dict | None:
    if row is None:
        return None
    return {
        "pk_id": row[0],
        "user_id": row[1],
        "email": row[2],
        "google_sub": row[3],
        "display_name": row[4],
        "group_id": row[5],
        "active": row[6],
        "created_at": row[7],
        "updated_at": row[8],
    }


def load_user_by_email(conn, email: str) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT id, user_id, email, google_sub, display_name, group_id, active, created_at, updated_at
        FROM users
        WHERE lower(email) = lower(%s)
        ORDER BY id
        LIMIT 1
        """,
        (email,),
    )
    return _to_user(cursor.fetchone())


def load_active_user_by_identity(conn, *, email: str, google_sub: str) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT id, user_id, email, google_sub, display_name, group_id, active, created_at, updated_at
        FROM users
        WHERE lower(email) = lower(%s)
          AND google_sub = %s
          AND active = true
        ORDER BY id
        """,
        (email, google_sub),
    )
    rows = cursor.fetchall()
    if len(rows) > 1:
        raise DatabaseConfigurationError("Multiple active users have the same Google identity")
    return _to_user(rows[0]) if rows else None


def list_active_users(conn) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT id, user_id, email, google_sub, display_name, group_id, active, created_at, updated_at
        FROM users
        WHERE active = true
        ORDER BY id, email
        """
    )
    return [_to_user(row) for row in cursor.fetchall()]


def load_user_avatar(conn, *, user_id: str) -> str | None:
    cursor = conn.cursor()
    cursor.execute(
        f"""
        SELECT {bounded_avatar("avatar_image_base64")}
        FROM users
        WHERE user_id = %s
        """,
        (user_id,),
    )
    row = cursor.fetchone()
    return readable(row[0]) if row is not None else None


def load_active_batch_user(conn, *, user_id: str) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT user_id, email, gmail_credential_secret_ref, group_id
        FROM users
        WHERE user_id = %s
          AND active = true
        LIMIT 1
        """,
        (user_id,),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "user_id": row[0],
        "email": row[1],
        "gmail_credential_secret_ref": row[2],
        "group_id": row[3],
    }


def load_active_user_by_email(conn, email: str) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT user_id, email, gmail_credential_secret_ref, group_id
        FROM users
        WHERE lower(email) = lower(%s)
          AND active = true
        ORDER BY id
        """,
        (email,),
    )
    rows = cursor.fetchall()
    if len(rows) > 1:
        raise DatabaseConfigurationError(f"Multiple active users have the email {email}")
    if not rows:
        return None
    row = rows[0]
    return {
        "user_id": row[0],
        "email": row[1],
        "gmail_credential_secret_ref": row[2],
        "group_id": row[3],
    }


def load_active_batch_gmail_targets(conn, *, user_id: str) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            card.card_type_id,
            card.account_id,
            card.display_name,
            card.payment_config,
            card_type.source_definition,
            target.target_key,
            target.gmail_query,
            target.processed_label_name
        FROM user_credit_cards AS card
        JOIN card_types AS card_type
          ON card_type.card_type_id = card.card_type_id
         AND card_type.active = true
        JOIN card_type_gmail_targets AS target
          ON target.card_type_id = card.card_type_id
         AND target.active = true
        WHERE card.user_id = %s
          AND card.active = true
        ORDER BY
            card.card_type_id,
            card.account_id,
            target.display_order,
            target.id
        """,
        (user_id,),
    )
    targets = [
        {
            "card_type_id": row[0],
            "account_id": row[1],
            "card_display_name": row[2],
            "payment_config": row[3],
            "source": row[4],
            "target_key": row[5],
            "query": row[6],
            "label_name": row[7],
        }
        for row in cursor.fetchall()
    ]
    return targets + _user_gmail_targets(conn, user_id=user_id)


def _user_gmail_targets(conn, *, user_id: str) -> list[dict]:


    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT source, target_key, gmail_query, processed_label_name
        FROM user_gmail_targets
        WHERE user_id = %s AND active = true
        ORDER BY display_order, id
        """,
        (user_id,),
    )
    return [
        {"source": row[0], "target_key": row[1], "query": row[2], "label_name": row[3]}
        for row in cursor.fetchall()
    ]


def load_group_user_profile(conn, *, current_user_id: str, current_group_id: str | None) -> dict:
    cursor = conn.cursor()
    cursor.execute(
        f"""
        SELECT user_id, display_name, {bounded_avatar("avatar_image_base64")}, group_id, updated_at
        FROM users
        WHERE user_id = %s AND active = true
        """,
        (current_user_id,),
    )
    current = cursor.fetchone()
    if current is None:
        return dict(DEFAULT_USER_PROFILE)

    group_name = "Unknown"
    latest_updated_at = current[4]
    if current_group_id is not None:
        cursor.execute(
            """
            SELECT group_name, updated_at
            FROM groups
            WHERE group_id = %s
            """,
            (current_group_id,),
        )
        group_row = cursor.fetchone()
        if group_row is not None:
            group_name = group_row[0]
            if group_row[1] is not None and (latest_updated_at is None or group_row[1] > latest_updated_at):
                latest_updated_at = group_row[1]

    return {
        "display_name": current[1],
        "group_name": group_name,
        "user_name": current[1],
        "icon_image_base64": readable(current[2]),
        "user_icon_image_base64": readable(current[2]),
        "updated_at": latest_updated_at,
    }


def update_group_user_profile(
    conn,
    *,
    current_user_id: str,
    current_group_id: str | None,
    display_name: str | None = None,
    group_name: str | None = None,
    icon_image_base64: str | None = None,
    update_icon_image_base64: bool = False,
) -> dict:
    cursor = conn.cursor()
    user_updates: list[str] = []
    user_params: list[object] = []
    if display_name is not None:
        user_updates.append("display_name = %s")
        user_params.append(display_name)
    if update_icon_image_base64:
        user_updates.append("avatar_image_base64 = %s")
        user_params.append(icon_image_base64)
    if user_updates:
        user_updates.append("updated_at = CURRENT_TIMESTAMP")
        user_params.append(current_user_id)
        cursor.execute(
            f"""
            UPDATE users
            SET {", ".join(user_updates)}
            WHERE user_id = %s
            """,
            tuple(user_params),
        )
    if current_group_id is not None and group_name is not None:
        cursor.execute(
            """
            UPDATE groups
            SET group_name = %s,
                updated_at = CURRENT_TIMESTAMP
            WHERE group_id = %s
            """,
            (group_name, current_group_id),
        )
    if user_updates or (current_group_id is not None and group_name is not None):
        conn.commit()
    return load_group_user_profile(conn, current_user_id=current_user_id, current_group_id=current_group_id)
