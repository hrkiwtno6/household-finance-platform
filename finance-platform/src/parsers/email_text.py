from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from core.source_files import logical_stem
from core.models import StagingTransaction
from parsers.base import Parser


AMOUNT_GOES_ON = re.compile(r"[\d,，.．]")
AMOUNT_CUT_SHORT = "an amount in the text goes on past what the pattern read"


class EmailTextParser(Parser):
    def parse(self, path: Path, source_definition: dict[str, Any]) -> list[StagingTransaction]:
        text = path.read_text(encoding=source_definition.get("options", {}).get("encoding", "utf-8"))
        entry_patterns = self._entry_patterns(source_definition)
        if entry_patterns:
            return self._parse_multiple_entries(path, source_definition, text, entry_patterns)

        patterns = source_definition.get("patterns", {})
        values = {key: self._match(key, pattern, text) for key, pattern in patterns.items()}
        source_record_id = self._source_record_id(path, source_definition, values)
        return [self._to_staging(source_definition["source"], source_record_id, values, text)]

    def _parse_multiple_entries(
        self,
        path: Path,
        source_definition: dict[str, Any],
        text: str,
        entry_patterns: list[str],
    ) -> list[StagingTransaction]:
        matches = []
        for entry_pattern in entry_patterns:
            matches.extend(re.finditer(entry_pattern, text, flags=re.MULTILINE | re.DOTALL))
        if not matches:
            raise ValueError(f"no email entries matched entry_patterns for {path.name}")

        records: list[StagingTransaction] = []
        for index, match in enumerate(sorted(matches, key=lambda item: item.start())):
            _refuse_a_cut_short_amount(match, "amount")
            values = {
                key: (match.group(key) or "").strip()
                for key in ("occurred_at", "merchant", "amount")
            }
            source_record_id = self._source_record_id(path, source_definition, values, entry_index=index)
            records.append(self._to_staging(source_definition["source"], source_record_id, values, text, index))
        return records

    def _to_staging(
        self,
        source: str,
        source_record_id: str,
        values: dict[str, str],
        raw_text: str,
        entry_index: int | None = None,
    ) -> StagingTransaction:
        payload = {"raw_text": raw_text}
        if entry_index is not None:
            payload["entry_index"] = entry_index
        return StagingTransaction(
            source=source,
            source_record_id=source_record_id,
            occurred_at_raw=values.get("occurred_at", ""),
            merchant_raw=values.get("merchant", ""),
            amount_raw=values.get("amount", ""),
            payload=payload,
        )

    def _source_record_id(
        self,
        path: Path,
        source_definition: dict[str, Any],
        values: dict[str, str],
        entry_index: int | None = None,
    ) -> str:
        options = source_definition.get("options", {})
        if options.get("source_record_id") == "filename_stem":
            base = logical_stem(path, source_definition)
            return f"{base}-{entry_index + 1}" if entry_index is not None else base

        seed = f"{source_definition['source']}|{values}"
        if entry_index is not None:
            seed = f"{seed}|{entry_index}"
        return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]

    def _entry_patterns(self, source_definition: dict[str, Any]) -> list[str]:
        options = source_definition.get("options", {})
        patterns = source_definition.get("entry_patterns") or options.get("entry_patterns")
        if patterns:
            return list(patterns)

        pattern = source_definition.get("entry_pattern") or options.get("entry_pattern")
        return [pattern] if pattern else []

    def _match(self, key: str, pattern: str, text: str) -> str:
        match = re.search(pattern, text, flags=re.MULTILINE)
        if not match:
            return ""
        if key == "amount":
            _refuse_a_cut_short_amount(match, "value")
        return match.group("value").strip()


def _refuse_a_cut_short_amount(match: re.Match[str], group: str) -> None:
    value = match.group(group)
    if not value or value.endswith("円"):
        return
    if AMOUNT_GOES_ON.match(match.string, match.end(group)):
        raise ValueError(AMOUNT_CUT_SHORT)
