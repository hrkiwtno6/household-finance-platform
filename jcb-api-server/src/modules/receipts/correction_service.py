

from __future__ import annotations


from src.infrastructure.household_write_lock import REQUEST_WAIT_MS, acquire_household_write_lock
from src.modules.receipts.reading_service import ReceiptNotFoundError
from src.modules.transactions.repository import PostgresTransactionRepository


UNKNOWN_CATEGORY = "この世帯の費目に無い費目がある"


class UnknownCategoryError(ValueError):
    pass


class ReceiptCorrectionService:
    def __init__(self, connection) -> None:
        self.connection = connection
        self.transactions = PostgresTransactionRepository(connection)

    def correct(self, *, receipt_id: str, group_id: str, actor_user_id: str,
                corrections: list[dict]) -> int:


        receipt = self._receipt(receipt_id, group_id)
        allowed = self._catalog(receipt["group_id"])
        for correction in corrections:
            category = correction.get("category")
            if category is not None and category not in allowed:
                raise UnknownCategoryError(f"{category} はこの世帯の費目に無い")

        cursor = self.connection.cursor()
        changed = 0
        for correction in corrections:
            fields, values = [], []
            if "category" in correction:

                fields += ["category = %s", "category_source = 'human'"]
                values.append(correction["category"])
            if "memo" in correction:
                fields.append("memo = %s")
                values.append(correction["memo"])
            if not fields:
                continue
            cursor.execute(
                "UPDATE transaction_line_items SET " + ", ".join(fields)
                + ", updated_at = CURRENT_TIMESTAMP "
                "WHERE transaction_id = %s AND line_number = %s",
                (*values, receipt["transaction_id"], correction["line_number"]),
            )
            changed += cursor.rowcount
        self.connection.commit()
        return changed

    def register(self, *, receipt_id: str, group_id: str, actor_user_id: str) -> int:


        self._receipt(receipt_id, group_id)
        acquire_household_write_lock(self.connection.cursor(), [group_id], wait_ms=REQUEST_WAIT_MS)

        receipt = self._receipt(receipt_id, group_id)
        confirmed = self.transactions.confirm_line_items(
            transaction_id=receipt["transaction_id"], confirmed_by=actor_user_id)

        cursor = self.connection.cursor()
        cursor.execute(

            "UPDATE transaction_details SET needs_review = false, is_edited = true "
            "WHERE transaction_id = %s AND group_id = %s",
            (receipt["transaction_id"], receipt["group_id"]),
        )
        self.connection.commit()
        return confirmed

    def _catalog(self, group_id: str) -> set[str]:
        cursor = self.connection.cursor()
        cursor.execute(
            "SELECT key FROM category_catalog WHERE group_id = %s AND active = true",
            (group_id,),
        )
        return {row[0] for row in cursor.fetchall()}

    def _receipt(self, receipt_id: str, group_id: str) -> dict:
        cursor = self.connection.cursor()
        cursor.execute(
            "SELECT receipt_id, group_id, owner_user_id, transaction_id FROM receipts "
            "WHERE receipt_id = %s AND group_id = %s",
            (receipt_id, group_id),
        )
        row = cursor.fetchone()
        if row is None:
            raise ReceiptNotFoundError(receipt_id)
        return dict(zip(("receipt_id", "group_id", "owner_user_id", "transaction_id"), row))
