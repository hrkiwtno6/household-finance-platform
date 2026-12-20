from __future__ import annotations

import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path

from core.storage import StoredRawFile
from core.utils import stable_slug


class GcsRawFileStore:
    def __init__(self, bucket_name: str, *, client=None, prefix: str = "raw") -> None:
        if not bucket_name:
            raise ValueError("FINANCE_RAW_BUCKET is required for GCS raw storage")
        if client is None:
            try:
                from google.cloud import storage
            except ImportError as exc:
                raise RuntimeError("google-cloud-storage is required for GCS raw storage") from exc
            client = storage.Client(project=os.getenv("GCP_PROJECT_ID") or None)
        self.bucket_name = bucket_name
        self.client = client
        self.prefix = prefix.strip("/")

    def save(self, source_definition: dict, input_path: Path, checksum: str) -> StoredRawFile:
        source = source_definition["source"]
        account_id = source_definition.get("account", {}).get("account_id", source)
        normalized_checksum = checksum.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", normalized_checksum):
            raise ValueError("checksum must be a SHA-256 hex digest")
        object_name = self._object_name(source_definition, input_path, normalized_checksum)
        blob = self.client.bucket(self.bucket_name).blob(object_name)
        blob.metadata = {
            "source": str(source),
            "account_id": str(account_id),
            "sha256": normalized_checksum,
        }
        try:
            blob.upload_from_filename(str(input_path), if_generation_match=0)
        except Exception as exc:


            if exc.__class__.__name__ != "PreconditionFailed":
                raise
        return StoredRawFile(parse_path=input_path, uri=f"gs://{self.bucket_name}/{object_name}")

    def _object_name(self, source_definition: dict, input_path: Path, checksum: str) -> str:
        account_id = source_definition.get("account", {}).get("account_id", source_definition["source"])
        account_slug = stable_slug(account_id)
        suffix = input_path.suffix.lower()
        if not re.fullmatch(r"\.[a-z0-9]{1,10}", suffix):
            suffix = ".dat"
        return f"{self.prefix}/{account_slug}/{checksum[:2]}/{checksum}{suffix}"


@contextmanager
def materialize_gcs_raw_file(uri: str, filename: str, *, client=None):
    match = re.fullmatch(r"gs://([^/]+)/(.+)", uri)
    if not match:
        raise ValueError("raw URI must be a gs:// URI")
    safe_filename = Path(filename).name
    if safe_filename != filename or not safe_filename:
        raise ValueError("temporary raw filename must not contain a path")
    if client is None:
        from google.cloud import storage
        client = storage.Client(project=os.getenv("GCP_PROJECT_ID") or None)
    with tempfile.TemporaryDirectory(prefix="finance-raw-") as temporary_directory:
        local_path = Path(temporary_directory) / safe_filename
        client.bucket(match.group(1)).blob(match.group(2)).download_to_filename(str(local_path))
        yield local_path
