from __future__ import annotations

from src.infrastructure.finance_platform_client import FinancePlatformClient
from src.infrastructure.postgres import postgres_connection
from src.modules.transactions.models import Transaction
from src.modules.transactions.repository import PostgresTransactionRepository
from src.modules.transactions.service import TransactionNotFoundError, TransactionWriteMissedError
from src.security.access_context import build_repository_scope
from src.security.authorization_additional import TRANSACTION_NOT_FOUND, TransactionNotVisibleError, require_transaction_access
from src.security.models import AccessContext


class CategorizationService:
    def __init__(
        self,
        *,
        repository_factory=PostgresTransactionRepository,
        finance_platform_factory=FinancePlatformClient,
        connection_factory=postgres_connection,
    ):
        self._repository_factory = repository_factory
        self._finance_platform_factory = finance_platform_factory
        self._connection_factory = connection_factory

    def record_category_feedback(self, row_id: int, status: str, access: AccessContext) -> Transaction:
        with self._connection_factory() as conn:
            repository = self._repository_factory(conn)


            repository.begin_household_write(access.group_id)
            current = self._get_transaction_by_id(repository, row_id, access)
            if current.deleted:


                raise TransactionNotFoundError(TRANSACTION_NOT_FOUND)
            merchant_normalized = current.merchant_normalized or current.merchant
            repository.record_category_feedback_bulk([{
                "merchant_name": current.merchant,
                "merchant_normalized": merchant_normalized,
                "category": current.category,
                "status": status,
            }], **build_repository_scope(access).as_kwargs())


            try:
                return require_transaction_access(repository, access, row_id=row_id)
            except TransactionNotVisibleError as exc:
                raise TransactionWriteMissedError("the written row could not be read back") from exc

    def record_category_feedback_bulk(self, items: list[dict], access: AccessContext) -> list[Transaction]:
        if not items:
            return []

        scope = build_repository_scope(access)
        with self._connection_factory() as conn:
            repository = self._repository_factory(conn)
            merchant_normalizeds = sorted({item["merchant_normalized"] for item in items})
            repository.record_category_feedback_bulk(
                items,
                **scope.as_kwargs(),
            )
            return repository.list_by_merchant_normalized(
                merchant_normalizeds,
                **scope.as_kwargs(),
            )

    @staticmethod
    def _get_transaction_by_id(
        repository,
        row_id: int,
        access: AccessContext,
    ) -> Transaction:


        try:
            return require_transaction_access(repository, access, row_id=row_id)
        except TransactionNotVisibleError as exc:
            raise TransactionNotFoundError(TRANSACTION_NOT_FOUND) from exc
