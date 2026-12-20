from __future__ import annotations

from src.modules.payment_flow.schedule_service import (
    PaymentScheduleDataError,
    PaymentWindow,
    settles,
)
from src.modules.transactions.models import TransactionSummaryResult
from src.modules.transactions.repository import PostgresTransactionRepository
from src.modules.transactions.service import TransactionUseCase


def list_payment_transactions(
    conn, window: PaymentWindow, *, viewer_user_id: str | None = None
) -> TransactionSummaryResult:


    transactions = PostgresTransactionRepository(conn).list_for_payment_window(
        source_labels=window.sources,
        start_date=window.start_date,
        end_date_exclusive=window.end_date_exclusive,
        personal_user_ids=window.personal_user_ids,
        shared_group_id=window.group_id,
        include_shared=window.include_shared,
    )
    for transaction in transactions:
        if transaction.source not in window.sources:
            raise PaymentScheduleDataError("Payment query returned an unexpected source")
        if transaction.usage_date is None or not (
            window.start_date <= transaction.usage_date.date() < window.end_date_exclusive
        ):
            raise PaymentScheduleDataError("Payment query returned a transaction outside billing window")
        if transaction.scope not in {"personal", "shared"}:
            raise PaymentScheduleDataError("Payment query returned an unexpected scope")


    repository = PostgresTransactionRepository(conn)
    transactions = TransactionUseCase(repository).name_who_registered_each_advance(
        transactions, group_id=window.group_id, viewer_user_id=viewer_user_id,
    )
    settling = [transaction for transaction in transactions if settles(transaction)]
    total = sum(transaction.amount for transaction in settling)
    count = len(settling)
    return TransactionSummaryResult(
        items=transactions,
        total=total,
        count=count,
        average=total // count if count else 0,
    )
