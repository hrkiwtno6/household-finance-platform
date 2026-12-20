

from __future__ import annotations

import hashlib
import uuid

ALLOWED_CONTENT_TYPES = ("image/jpeg", "image/png", "image/heic", "image/webp")
COLUMNS = ("receipt_id", "group_id", "owner_user_id", "object_name",
           "content_type", "byte_size", "content_sha256", "transaction_id")


UNSUPPORTED_RECEIPT_IMAGE = "扱えない画像（JPEG・PNG・HEIC・WebP だけを受け取る）"
EMPTY_RECEIPT_IMAGE = "中身が空の画像は受け取らない"


class UnsupportedReceiptImageError(ValueError):
    pass


class EmptyReceiptImageError(UnsupportedReceiptImageError):
    pass


class ReceiptUploadService:
    def __init__(self, connection, images) -> None:
        self.connection = connection
        self.images = images

    def upload(self, *, group_id: str, owner_user_id: str,
               content: bytes, content_type: str) -> dict:
        if content_type not in ALLOWED_CONTENT_TYPES:
            raise UnsupportedReceiptImageError(
                f"{content_type} は扱えない。対応: {', '.join(ALLOWED_CONTENT_TYPES)}")
        if not content:
            raise EmptyReceiptImageError(EMPTY_RECEIPT_IMAGE)

        checksum = hashlib.sha256(content).hexdigest()
        existing = self._find(owner_user_id=owner_user_id, checksum=checksum)
        if existing is not None:

            return existing


        object_name = f"{group_id}/{checksum}"
        self.images.put(object_name=object_name, content=content, content_type=content_type)

        receipt_id = f"rcp-{uuid.uuid4().hex[:16]}"
        cursor = self.connection.cursor()
        cursor.execute(
            "INSERT INTO receipts (receipt_id, group_id, owner_user_id, object_name, "
            "                      content_type, byte_size, content_sha256) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) "

            "ON CONFLICT (owner_user_id, content_sha256) DO NOTHING",
            (receipt_id, group_id, owner_user_id, object_name,
             content_type, len(content), checksum),
        )
        self.connection.commit()
        return self._find(owner_user_id=owner_user_id, checksum=checksum)

    def _find(self, *, owner_user_id: str, checksum: str) -> dict | None:
        cursor = self.connection.cursor()
        cursor.execute(
            "SELECT " + ", ".join(COLUMNS) + " FROM receipts "
            "WHERE owner_user_id = %s AND content_sha256 = %s",
            (owner_user_id, checksum),
        )
        row = cursor.fetchone()
        return dict(zip(COLUMNS, row)) if row else None
