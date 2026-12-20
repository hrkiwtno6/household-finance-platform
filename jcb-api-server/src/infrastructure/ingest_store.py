

from __future__ import annotations

import hashlib
from base64 import urlsafe_b64decode

import psycopg2
from psycopg2.extras import RealDictCursor

from src.infrastructure.postgres import postgres_connection


GMAIL_KIND = "gmail"
GMAIL_MEDIA_TYPE = "text/plain"
APP_NOTIFICATION_KIND = "app_notification"

PENDING_STATUSES = ("unprocessed", "ingested", "error")

_UPDATE_STATE = """
    UPDATE ingest_messages
    SET status = %s,
        gmail_label_name = COALESCE(%s, gmail_label_name),
        labeled_at = CASE WHEN %s IS NULL THEN labeled_at ELSE current_timestamp END,
        error_message = %s,
        processed_at = CASE WHEN %s = 'processed' THEN current_timestamp ELSE processed_at END,
        attempts = attempts + 1,
        updated_at = current_timestamp
    WHERE owner_user_id = %s AND message_id = %s
"""


def decode_gmail_body(raw_body_base64: str) -> bytes:


    missing_padding = len(raw_body_base64) % 4
    if missing_padding:
        raw_body_base64 += "=" * (4 - missing_padding)
    return urlsafe_b64decode(raw_body_base64)


def document_id_for(source: str, owner_user_id: str, checksum: str) -> str:


    return f"{source}/{owner_user_id}/{checksum}"


def _with_branch_stripped(source_record_id: str) -> str | None:


    base, dash, branch = source_record_id.rpartition("-")
    if dash and base and branch.isdigit():
        return base
    return None


def record_states(conn, updates: list[dict]) -> None:


    if not updates:
        return
    cursor = conn.cursor()
    for update in updates:
        cursor.execute(_UPDATE_STATE, _state_parameters(update))
    conn.commit()


def _state_parameters(update: dict) -> tuple:
    return (
        update["status"],
        update.get("label_name"),
        update.get("label_name"),
        update.get("error_message"),
        update["status"],
        update["owner_user_id"],
        update["message_id"],
    )


class PostgresCanonicalWriter:


    UPSERT = """
        INSERT INTO canonical_transactions
            (transaction_id, owner_user_id, group_id, source, source_record_id,
             document_id, account_id, account_name, occurred_at, merchant_name,
             amount, currency)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (owner_user_id, source, source_record_id) DO UPDATE SET
            transaction_id = excluded.transaction_id,
            group_id = excluded.group_id,
            document_id = COALESCE(excluded.document_id, canonical_transactions.document_id),
            account_id = excluded.account_id,
            account_name = excluded.account_name,
            occurred_at = excluded.occurred_at,
            merchant_name = excluded.merchant_name,
            amount = excluded.amount,
            currency = excluded.currency,
            updated_at = current_timestamp
    """

    def __init__(self, *, owner_user_id: str, group_id: str, document_ids: dict[str, str],
                 connection_factory=postgres_connection):
        self._owner_user_id = owner_user_id
        self._group_id = group_id
        self._document_ids = dict(document_ids)
        self._connection_factory = connection_factory

    def save_batch(self, source: str, records: list, batch_id: str | None = None) -> str:
        return self.save_batches([(source, records, batch_id)])[0]

    def save_batches(self, batches: list) -> list[str]:
        rows = [
            self._row(record)
            for _source, records, _batch_id in batches
            for record in records
        ]
        if rows:
            with self._connection_factory() as conn:
                cursor = conn.cursor()
                cursor.executemany(self.UPSERT, rows)
                conn.commit()
        return [
            f"postgres://canonical_transactions?source={source}&batch_id={batch_id}"
            for source, _records, batch_id in batches
        ]

    def _row(self, record) -> tuple:
        return (
            record.transaction_id,
            record.owner_user_id or self._owner_user_id,
            self._group_id,
            record.source,
            record.source_record_id,
            self._document_of(record.source_record_id),
            record.account_id,
            record.account_name,
            record.occurred_at,
            record.merchant_name,
            record.amount,
            record.currency,
        )

    def _document_of(self, source_record_id: str | None) -> str | None:


        if not source_record_id:
            return None
        found = self._document_ids.get(source_record_id)
        if found is None:
            message_id = _with_branch_stripped(source_record_id)
            if message_id is not None:
                found = self._document_ids.get(message_id)
        return found


class PostgresIngestStore:
    def __init__(self, *, connection_factory=postgres_connection):
        self._connection_factory = connection_factory

    def known_message_ids(self, owner_user_id: str) -> set[str]:
        with self._connection_factory() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT message_id FROM ingest_messages WHERE owner_user_id = %s",
                (owner_user_id,),
            )
            return {row[0] for row in cursor.fetchall()}

    def store_messages(self, messages: list[dict]) -> list[dict]:


        stored: list[dict] = []
        if not messages:
            return stored
        with self._connection_factory() as conn:
            for message in messages:
                stored.append(self._store_one(conn, message))
            conn.commit()
        return stored

    def _store_one(self, conn, message: dict) -> dict:
        body: bytes = message["body"]
        checksum = hashlib.sha256(body).hexdigest()
        source = message["source"]
        owner_user_id = message["owner_user_id"]
        group_id = message["group_id"]
        document_id = document_id_for(source, owner_user_id, checksum)

        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO source_documents
                (document_id, owner_user_id, group_id, kind, source, external_id,
                 content, content_sha256, media_type, received_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            -- The same body can arrive under a second message id. One row of
            -- bytes, two messages pointing at it.
            ON CONFLICT (owner_user_id, source, content_sha256) DO NOTHING
            RETURNING document_id
            """,
            (
                document_id,
                owner_user_id,
                group_id,
                message.get("kind", GMAIL_KIND),
                source,
                message["message_id"],
                psycopg2.Binary(body),
                checksum,
                message.get("media_type", GMAIL_MEDIA_TYPE),
                message.get("received_at"),
            ),
        )
        row = cursor.fetchone()
        if row is None:
            cursor.execute(
                "SELECT document_id FROM source_documents "
                "WHERE owner_user_id = %s AND source = %s AND content_sha256 = %s",
                (owner_user_id, source, checksum),
            )
            document_id = cursor.fetchone()[0]

        cursor.execute(
            """
            INSERT INTO ingest_messages
                (owner_user_id, message_id, source, status, document_id, received_at)
            VALUES (%s, %s, %s, 'unprocessed', %s, %s)
            ON CONFLICT (owner_user_id, message_id) DO UPDATE SET
                document_id = COALESCE(ingest_messages.document_id, excluded.document_id),
                updated_at = current_timestamp
            RETURNING message_id, source, status, document_id
            """,
            (owner_user_id, message["message_id"], source, document_id, message.get("received_at")),
        )
        message_id, source, status, document_id = cursor.fetchone()
        return {
            "message_id": message_id,
            "source": source,
            "status": status,
            "document_id": document_id,
            "owner_user_id": owner_user_id,
        }

    def pending_messages(self, owner_user_id: str, statuses=PENDING_STATUSES) -> list[dict]:
        with self._connection_factory() as conn:
            cursor = conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                """
                SELECT owner_user_id, message_id, source, status, document_id,
                       gmail_label_name, error_message, received_at
                FROM ingest_messages
                WHERE owner_user_id = %s AND status = ANY(%s)
                ORDER BY received_at NULLS LAST, message_id
                """,
                (owner_user_id, list(statuses)),
            )
            return [dict(row) for row in cursor.fetchall()]

    def bodies_for(self, document_ids: list[str]) -> dict[str, bytes]:
        if not document_ids:
            return {}
        with self._connection_factory() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT document_id, content FROM source_documents WHERE document_id = ANY(%s)",
                (sorted(set(document_ids)),),
            )
            return {row[0]: bytes(row[1]) for row in cursor.fetchall()}

    def canonical_writer(self, *, owner_user_id: str, group_id: str, document_ids: dict[str, str]):
        return PostgresCanonicalWriter(
            owner_user_id=owner_user_id,
            group_id=group_id,
            document_ids=document_ids,
            connection_factory=self._connection_factory,
        )

    def update_states(self, updates: list[dict]) -> None:


        if not updates:
            return
        with self._connection_factory() as conn:
            record_states(conn, updates)

    def notice_state(self, owner_user_id: str, message_id: str) -> dict | None:


        with self._connection_factory() as conn:
            cursor = conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute(
                """
                SELECT msg.status, msg.source, msg.document_id, doc.content_sha256
                FROM ingest_messages AS msg
                LEFT JOIN source_documents AS doc ON doc.document_id = msg.document_id
                WHERE msg.owner_user_id = %s AND msg.message_id = %s
                """,
                (owner_user_id, message_id),
            )
            row = cursor.fetchone()
            return dict(row) if row is not None else None

    def recent_message_count(self, owner_user_id: str, *, prefix: str) -> int:
        with self._connection_factory() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT count(*)
                FROM ingest_messages
                WHERE owner_user_id = %s
                  AND starts_with(message_id, %s)
                  AND queued_at > localtimestamp - interval '24 hours'
                """,
                (owner_user_id, prefix),
            )
            return int(cursor.fetchone()[0])
