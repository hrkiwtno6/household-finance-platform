

from __future__ import annotations

import os


class ReceiptImageStoreError(RuntimeError):
    pass


class GcsReceiptImageStore:
    def __init__(self, bucket_name: str | None = None, client=None) -> None:
        self.bucket_name = bucket_name or os.getenv("RECEIPT_BUCKET", "")
        if not self.bucket_name:
            raise ReceiptImageStoreError("RECEIPT_BUCKET is not configured")
        self._client = client

    @property
    def client(self):
        if self._client is None:
            try:
                from google.cloud import storage
            except ImportError as exc:
                raise ReceiptImageStoreError(
                    "google-cloud-storage is required to store receipt images") from exc
            self._client = storage.Client(project=os.getenv("GCP_PROJECT_ID") or None)
        return self._client

    def get(self, *, object_name: str) -> bytes:
        return self.client.bucket(self.bucket_name).blob(object_name).download_as_bytes()

    def put(self, *, object_name: str, content: bytes, content_type: str) -> str:


        blob = self.client.bucket(self.bucket_name).blob(object_name)
        blob.upload_from_string(content, content_type=content_type)
        return object_name
