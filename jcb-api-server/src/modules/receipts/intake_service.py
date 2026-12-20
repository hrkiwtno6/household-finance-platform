

from __future__ import annotations

from src.infrastructure.household_write_lock import LedgerBusyError, is_busy
from src.modules.receipts.reading_service import ReceiptNotFoundError, ReceiptReadingService
from src.modules.receipts.service import ReceiptUploadService
from src.modules.transactions.repository import PostgresTransactionRepository


class ReceiptReadingFailed(RuntimeError):


    def __init__(self, receipt_id: str, cause: Exception) -> None:
        super().__init__(f"レシートを読み取れなかった: {cause}")
        self.receipt_id = receipt_id
        self.cause = cause


class ReceiptIntakeService:
    def __init__(self, connection, images, reader) -> None:
        self.connection = connection
        self.images = images
        self.reader = reader

    def intake(self, *, group_id: str, owner_user_id: str,
               content: bytes, content_type: str) -> dict:
        receipt = ReceiptUploadService(self.connection, self.images).upload(
            group_id=group_id, owner_user_id=owner_user_id,
            content=content, content_type=content_type)
        return self._read(receipt["receipt_id"], group_id)

    def reread(self, *, receipt_id: str, group_id: str) -> dict:
        return self._read(receipt_id, group_id)

    def _read(self, receipt_id: str, group_id: str) -> dict:
        try:
            read = ReceiptReadingService(
                self.connection, self.images, self.reader).read_into_ledger(
                    receipt_id=receipt_id, group_id=group_id)
        except ReceiptNotFoundError:
            raise
        except Exception as exc:


            self.connection.rollback()
            if not (isinstance(exc, LedgerBusyError) or is_busy(exc)):
                raise ReceiptReadingFailed(receipt_id, exc) from exc


            failure = LedgerBusyError()
        else:
            return self._with_line_items(receipt_id, read["transaction_id"])
        raise failure from None

    def _with_line_items(self, receipt_id: str, transaction_id: str) -> dict:
        cursor = self.connection.cursor()
        cursor.execute(
            "SELECT merchant, usage_date, amount FROM transaction_details "
            "WHERE transaction_id = %s",
            (transaction_id,),
        )
        row = cursor.fetchone()
        items = PostgresTransactionRepository(self.connection).list_line_items(
            transaction_ids=[transaction_id])
        return {
            "receipt_id": receipt_id,
            "transaction_id": transaction_id,
            "merchant": row[0] if row else "",
            "usage_date": row[1].isoformat() if row and row[1] else None,
            "amount": int(row[2]) if row and row[2] is not None else 0,
            "line_items": [self._presented(item) for item in items],
        }

    @staticmethod
    def _presented(item: dict) -> dict:


        return {
            "line_number": item["line_number"],
            "name": item["name"],
            "amount": item["amount"],
            "category": item["category"],
            "category_source": item["category_source"],
            "ai_category": item["ai_category"],
            "ai_confidence": float(item["ai_confidence"]) if item["ai_confidence"] is not None else None,
            "ai_model": item["ai_model"],
            "ai_prompt_version": item["ai_prompt_version"],
            "confirmed_at": item["confirmed_at"].isoformat() if item["confirmed_at"] else None,
            "memo": item["memo"],
        }
