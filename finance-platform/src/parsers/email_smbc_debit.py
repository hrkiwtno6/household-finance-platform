from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

from core.models import StagingTransaction
from core.source_files import logical_stem
from parsers.base import Parser


DEBIT_DATE = re.compile(r"口座引落予定日[:：]\s*(?P<year>\d{4})年(?P<month>\d{2})月(?P<day>\d{2})日")


ENTRY = re.compile(
    r"◆明細[^\n]*\n+\s*引落金額[:：]\s*(?P<amount>[\d,]+)\s*円\s*\n+\s*内容\s*[:：]\s*(?P<merchant>[^\n]*)",
    re.MULTILINE,
)


class EmailSmbcDebitParser(Parser):


    def parse(self, path: Path, source_definition: dict[str, Any]) -> list[StagingTransaction]:
        options = source_definition.get("options", {})
        text = path.read_text(encoding=options.get("encoding", "utf-8"))

        date_match = DEBIT_DATE.search(text)
        if not date_match:
            raise ValueError(f"口座引落予定日が見つからない: {path.name}")
        occurred_at = f"{date_match['year']}/{date_match['month']}/{date_match['day']}"

        entries = list(ENTRY.finditer(text))
        if not entries:
            raise ValueError(f"◆明細 が1件も無い: {path.name}")

        allowed = options.get("allowed_entries", [])
        records: list[StagingTransaction] = []
        for index, entry in enumerate(entries):
            merchant = self._normalize(entry["merchant"])
            rule = self._allowed_entry(merchant, allowed)
            if rule is None:
                continue
            amount = rule.get("amount")
            if amount is None:
                amount = int(entry["amount"].replace(",", ""))
            records.append(
                StagingTransaction(
                    source=source_definition["source"],
                    source_record_id=self._source_record_id(path, source_definition, index),
                    occurred_at_raw=occurred_at,
                    merchant_raw=merchant,
                    amount_raw=str(amount),
                    payload={"raw_text": text, "entry_index": index},
                )
            )
        return records

    @staticmethod
    def _normalize(raw: str) -> str:


        return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", raw)).strip()

    @classmethod
    def _allowed_entry(cls, merchant: str, allowed: list[dict[str, Any]]) -> dict[str, Any] | None:


        for entry in allowed:
            if cls._normalize(entry["contains"]) in merchant:
                return entry
        return None

    @staticmethod
    def _source_record_id(path: Path, source_definition: dict[str, Any], index: int) -> str:


        stem = logical_stem(path, source_definition)
        return f"{stem}-{index + 1}"
