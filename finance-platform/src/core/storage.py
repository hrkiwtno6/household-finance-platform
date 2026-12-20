from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, Union

from core.models import CanonicalTransaction, IngestedFile, StagingTransaction

StorageLocation = Union[Path, str]


@dataclass(frozen=True)
class StoredRawFile:
    parse_path: Path
    uri: str


class RawFileStore(Protocol):
    def save(self, source_definition: dict, input_path: Path, checksum: str) -> StoredRawFile:
        ...


class IngestionRegistry(Protocol):
    def append(self, record: IngestedFile) -> None:
        ...

    def has_checksum(self, checksum: str) -> bool:
        ...


class StagingBatchWriter(Protocol):
    def save_batch(
        self, source: str, records: list[StagingTransaction], batch_id: str | None = None
    ) -> StorageLocation:
        ...


class CanonicalBatchWriter(Protocol):
    def save_batch(
        self, source: str, records: list[CanonicalTransaction], batch_id: str | None = None
    ) -> StorageLocation:
        ...


class CompositeBatchWriter:


    def __init__(self, primary, mirrors: list) -> None:
        self.primary = primary
        self.mirrors = mirrors

    def save_batch(self, source: str, records: list, batch_id: str | None = None) -> StorageLocation:
        return self.save_batches([(source, records, batch_id)])[0]

    def save_batches(self, batches: list[tuple[str, list, str | None]]) -> list[StorageLocation]:
        materialized = [(source, list(records), batch_id) for source, records, batch_id in batches]
        locations = [self.primary.save_batch(source, records, batch_id) for source, records, batch_id in materialized]
        staged = []
        try:
            for mirror in self.mirrors:
                stage = getattr(mirror, "stage_batches", None)
                if stage is not None:
                    prepared = stage(materialized)
                    if prepared is not None:
                        staged.append(prepared)
                    continue
                save_many = getattr(mirror, "save_batches", None)
                if save_many is None:
                    for source, records, batch_id in materialized:
                        mirror.save_batch(source, records, batch_id)
                else:
                    save_many(materialized)
            for prepared in staged:
                prepared.commit()
        finally:
            for prepared in staged:
                prepared.discard()
        return locations

