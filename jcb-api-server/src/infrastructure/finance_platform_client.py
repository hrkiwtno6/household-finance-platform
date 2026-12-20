from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from tempfile import TemporaryDirectory


class FinancePlatformClient:


    def __init__(
        self,
        source_root: Path | None = None,
        projection_input_reader=None,
    ) -> None:
        self.source_root = source_root or self._default_source_root()
        self._projection_input_reader = projection_input_reader

    def ingest_queued_bodies(
        self, messages: list[dict], canonical_writer, *, group_id: str | None = None,
    ) -> list[dict]:


        if not messages:
            return []
        entry_rules = self._household_entry_rules(group_id)
        feedback_rows = self._canonical_reader().category_feedback_rows(group_id=group_id)
        src_path = self.source_root / "src"
        if str(src_path) not in sys.path:
            sys.path.insert(0, str(src_path))
        rebuild_source_exports_batch = self._load_finance_platform_rebuild_batch()

        with TemporaryDirectory(prefix="finance-ingest-") as directory:
            inputs = []
            for message in messages:
                raw_path = Path(directory) / f"{message['message_id']}.txt"
                raw_path.write_bytes(message["body"])
                inputs.append({
                    "key": message["message_id"],
                    "source": message["source"],
                    "raw_path": raw_path,
                    "owner_user_id": message.get("owner_user_id"),
                })
            return rebuild_source_exports_batch(
                inputs, self.source_root, canonical_writer, feedback_rows=feedback_rows, entry_rules=entry_rules,
            )

    def project_dashboard_transactions_by_message_ids(
        self, message_ids: list[str], *, owner_user_id: str | None = None, group_id: str | None = None
    ) -> list[dict]:


        if not owner_user_id or not group_id:
            raise ValueError("owner_user_id and group_id are required to choose whose notices to project")
        build_projection = self._load_finance_platform_dashboard_projection_builder()
        reader = self._projection_input_reader
        if reader is None:
            from src.infrastructure.canonical_projection_reader import PostgresCanonicalProjectionReader
            reader = PostgresCanonicalProjectionReader()
        rows = reader.canonical_rows_for_messages(
            owner_user_id=owner_user_id, group_id=group_id, message_ids=message_ids
        )
        category_rules, embedding_config = self._household_classification_config(reader, group_id)
        return build_projection(
            self.source_root, source_record_id_filter=set(message_ids), canonical_records=rows,
            feedback_rows=reader.category_feedback_rows(group_id=group_id), overrides={}, manual_records=[],
            category_rules=category_rules, embedding_config=embedding_config,
        )

    def project_dashboard_transactions_for_account(
        self, *, owner_user_id: str, group_id: str, account_id: str,
    ) -> list[dict]:


        if not owner_user_id or not group_id:
            raise ValueError("owner_user_id and group_id go together")
        build_projection = self._load_finance_platform_dashboard_projection_builder()
        reader = self._projection_input_reader
        if reader is None:
            from src.infrastructure.canonical_projection_reader import PostgresCanonicalProjectionReader
            reader = PostgresCanonicalProjectionReader()
        rows = reader.canonical_rows_for_account(
            owner_user_id=owner_user_id, group_id=group_id, account_id=account_id
        )
        category_rules, embedding_config = self._household_classification_config(reader, group_id)
        return build_projection(
            self.source_root, canonical_records=rows,
            feedback_rows=reader.category_feedback_rows(group_id=group_id), overrides={}, manual_records=[],
            category_rules=category_rules, embedding_config=embedding_config,
        )

    def _canonical_reader(self):
        reader = self._projection_input_reader
        if reader is None:
            from src.infrastructure.canonical_projection_reader import PostgresCanonicalProjectionReader
            reader = PostgresCanonicalProjectionReader()
        return reader

    def canonical_owners_for_transactions(self, transaction_ids: list[str]) -> dict[str, str]:


        return self._canonical_reader().canonical_owners_for(list(transaction_ids))

    def category_descriptions(self) -> dict[str, str]:


        base = self._load_finance_platform_mapping_loader()(
            "category_embeddings", self.source_root)
        return {row["key"]: row.get("description", "") for row in base.get("categories", [])}

    def _household_entry_rules(self, group_id: str | None) -> dict:


        from src.modules.ingest_entry_rules import build_entry_rules

        if not group_id:
            raise ValueError("group_id is required to choose which entries to ingest")
        reader = self._projection_input_reader
        if reader is None:
            from src.infrastructure.canonical_projection_reader import PostgresCanonicalProjectionReader

            reader = PostgresCanonicalProjectionReader()
        return build_entry_rules(reader.ingest_entry_rules(group_id=group_id))

    def _load_finance_platform_rebuild_batch(self):
        src_path = self.source_root / "src"
        if str(src_path) not in sys.path:
            sys.path.insert(0, str(src_path))

        from interfaces.api.gmail_ingestion import rebuild_source_exports_batch

        return rebuild_source_exports_batch

    def _household_classification_config(self, reader, group_id: str) -> tuple[dict, dict]:


        from src.modules.classification_config import build_embedding_config, build_rules_config

        catalog = reader.category_catalog_rows(group_id=group_id)
        rules = build_rules_config(reader.category_merchant_rules(group_id=group_id), catalog)
        base = self._load_finance_platform_mapping_loader()("category_embeddings", self.source_root)
        embeddings = build_embedding_config(base, reader.category_examples(group_id=group_id), catalog)
        return rules, embeddings

    def _load_finance_platform_mapping_loader(self):
        src_path = self.source_root / "src"
        if str(src_path) not in sys.path:
            sys.path.insert(0, str(src_path))


        from interfaces.api.source_files import load_mapping

        return load_mapping

    def _load_finance_platform_dashboard_projection_builder(self):
        src_path = self.source_root / "src"
        if str(src_path) not in sys.path:
            sys.path.insert(0, str(src_path))

        from interfaces.api.projection import build_transaction_projection

        return build_transaction_projection

    def merchant_key_function(self):


        build = self._load_finance_platform_merchant_key()
        return build(self.source_root)

    def _load_finance_platform_merchant_key(self):
        src_path = self.source_root / "src"
        if str(src_path) not in sys.path:
            sys.path.insert(0, str(src_path))

        from interfaces.api.merchant_key import merchant_key_function

        return merchant_key_function

    def app_notification_sources(self) -> dict[str, dict]:


        sources, _accepts, _body = self._load_finance_platform_app_notifications()
        return sources(self.source_root)

    def accepts_notice(self, accept_pattern: str, *, title: str | None, text: str | None, big_text: str | None) -> bool:
        _sources, accepts, _body = self._load_finance_platform_app_notifications()
        return accepts(accept_pattern, title=title, text=text, big_text=big_text)

    def notice_body(
        self,
        *,
        package: str,
        notification_key: str,
        posted_at_ms: int,
        title: str | None,
        text: str | None,
        big_text: str | None,
    ) -> bytes:
        _sources, _accepts, body = self._load_finance_platform_app_notifications()
        return body(
            package=package,
            notification_key=notification_key,
            posted_at_ms=posted_at_ms,
            title=title,
            text=text,
            big_text=big_text,
        )

    def _load_finance_platform_app_notifications(self):
        src_path = self.source_root / "src"
        if str(src_path) not in sys.path:
            sys.path.insert(0, str(src_path))

        from interfaces.api.app_notifications import accepts_notice, app_notification_sources, notice_body

        return app_notification_sources, accepts_notice, notice_body

    @staticmethod
    def parse_received_at(detail: dict) -> datetime | None:
        internal_date = detail.get("internalDate")
        if not internal_date:
            return None
        try:
            return datetime.fromtimestamp(int(internal_date) / 1000, tz=timezone.utc)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _default_source_root() -> Path:
        configured = os.getenv("FINANCE_PLATFORM_SOURCE_ROOT")
        if configured:
            return Path(configured)
        return Path(__file__).resolve().parents[3] / "finance-platform"
