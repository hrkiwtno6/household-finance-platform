

from __future__ import annotations

import uuid
from datetime import datetime

from src.infrastructure import clock
from src.infrastructure.finance_platform_client import FinancePlatformClient
from src.infrastructure.household_write_lock import REQUEST_WAIT_MS, acquire_household_write_lock
from src.infrastructure.origin_stamp import stamp_rows_named
from src.modules.transactions.repository import PostgresTransactionRepository


class ReceiptNotFoundError(LookupError):
    pass


class ReceiptReadingService:
    def __init__(self, connection, images, reader, finance_platform=None) -> None:
        self.connection = connection
        self.images = images
        self.reader = reader
        self.finance_platform = finance_platform or FinancePlatformClient()

    def read_into_ledger(self, *, receipt_id: str, group_id: str) -> dict:
        receipt = self._receipt(receipt_id, group_id)
        image = self.images.get(object_name=receipt["object_name"])
        choices = self._choices(receipt["group_id"])
        reading = self.reader.read(
            content=image, content_type=receipt["content_type"], choices=choices)

        items = self._classified(reading, choices)


        acquire_household_write_lock(self.connection.cursor(), [group_id], wait_ms=REQUEST_WAIT_MS)


        receipt = self._receipt(receipt_id, group_id, for_update=True)
        transaction_id = receipt["transaction_id"] or f"txn-rcp-{uuid.uuid4().hex[:16]}"
        self._write_transaction(receipt, reading, transaction_id)


        stamp_rows_named(self.connection.cursor(), [transaction_id], group_ids=[group_id])
        PostgresTransactionRepository(self.connection).replace_line_items(
            transaction_id=transaction_id,
            group_id=receipt["group_id"],
            owner_user_id=receipt["owner_user_id"],
            items=items,
        )
        cursor = self.connection.cursor()
        cursor.execute(
            "UPDATE receipts SET transaction_id = %s, updated_at = CURRENT_TIMESTAMP "
            "WHERE receipt_id = %s",
            (transaction_id, receipt_id),
        )
        self.connection.commit()
        return {"receipt_id": receipt_id, "transaction_id": transaction_id,
                "line_items": len(items)}

    def _classified(self, reading: dict, choices: dict[str, str]) -> list[dict]:


        items = []
        for index, item in enumerate(reading.get("line_items") or [], start=1):
            answered = str(item.get("category") or "")
            category = answered if answered in choices else "uncategorized"
            items.append({
                "line_number": index,
                "name": item.get("name") or "",
                "amount": int(item.get("amount") or 0),
                "category": category,
                "category_source": "ai",
                "ai_category": category,
                "ai_model": self.reader.model,
                "ai_prompt_version": self.reader.prompt_version,
            })
        return items

    def _choices(self, group_id: str) -> dict[str, str]:


        cursor = self.connection.cursor()
        cursor.execute(
            "SELECT key, label FROM category_catalog "
            "WHERE group_id = %s AND active = true ORDER BY key",
            (group_id,),
        )
        rows = cursor.fetchall()
        descriptions = self.finance_platform.category_descriptions()
        return {key: descriptions.get(key) or label for key, label in rows}

    def _write_transaction(self, receipt: dict, reading: dict, transaction_id: str) -> None:


        occurred_at = reading.get("occurred_at") or ""
        try:
            usage_date = datetime.strptime(occurred_at, "%Y-%m-%d")
        except ValueError:


            usage_date = clock.now().replace(tzinfo=None)
        cursor = self.connection.cursor()
        cursor.execute(
            "INSERT INTO transaction_details "
            "(transaction_id, source, source_record_id, usage_date, merchant, amount, "
            " group_id, personal_user_id, scope, needs_review) "
            "VALUES (%s, 'receipt_image_v1', %s, %s, %s, %s, %s, %s, 'shared', true) "
            "ON CONFLICT DO NOTHING",
            (transaction_id, receipt["receipt_id"], usage_date,
             reading.get("merchant_name") or "", int(reading.get("total_amount") or 0),
             receipt["group_id"], receipt["owner_user_id"]),
        )

    def _receipt(self, receipt_id: str, group_id: str, *, for_update: bool = False) -> dict:
        columns = ("receipt_id", "group_id", "owner_user_id", "object_name",
                   "content_type", "transaction_id")
        cursor = self.connection.cursor()
        cursor.execute(
            "SELECT " + ", ".join(columns) + " FROM receipts "
            "WHERE receipt_id = %s AND group_id = %s" + (" FOR UPDATE" if for_update else ""),
            (receipt_id, group_id),
        )
        row = cursor.fetchone()
        if row is None:
            raise ReceiptNotFoundError(receipt_id)
        return dict(zip(columns, row))
