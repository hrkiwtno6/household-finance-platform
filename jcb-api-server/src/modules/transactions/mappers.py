from __future__ import annotations

from src.modules.payment_flow.card_index import SourceCardIndex
from src.modules.transactions.models import CategoryMonthlyTotalResult, DashboardMonthlySummaryResult, DashboardSummaryResult, Transaction, TransactionDraft, TransactionSummaryResult
from src.modules.transactions.schemas import (
    CategoryMonthlyTotalItem,
    DashboardMonthlySummaryItem,
    DashboardSummaryItem,
    TransactionItem,
    TransactionSummary,
    TransactionUpsertRequest,
)


def to_transaction_item(transaction: Transaction, card_index: SourceCardIndex) -> TransactionItem:


    card = card_index.card_or_none(transaction.source)
    return TransactionItem(
        id=transaction.id,
        transaction_id=transaction.transaction_id,
        message_id=transaction.message_id,
        source=transaction.source,
        source_record_id=transaction.source_record_id,
        scope=transaction.scope,
        usage_date=transaction.usage_date,
        amount=transaction.amount,
        merchant=transaction.merchant,
        is_edited=transaction.is_edited,
        merchant_normalized=transaction.merchant_normalized,
        category=transaction.category,
        category_source=transaction.category_source,
        category_score=transaction.category_score,
        card_id=card.card_id if card is not None else None,
        card_label=card.label if card is not None else None,
        needs_review=transaction.needs_review,
        category_feedback_status=transaction.category_feedback_status,
        category_feedback_updated_at=transaction.category_feedback_updated_at,
        deleted=transaction.deleted,
        deleted_at=transaction.deleted_at,
        deletion_reason=transaction.deletion_reason,
        settlement_status=transaction.settlement_status,
        settlement_override=transaction.settlement_override,
        advance_group_id=transaction.advance_group_id,
        advance_payer_user_id=transaction.advance_payer_user_id,
        advance_registered_by=transaction.advance_registered_by,
        personal_user_id=transaction.personal_user_id,
        advance_total=transaction.advance_total,
        advance_members=transaction.advance_members,
        merchant_learnable=transaction.merchant_learnable,
    )


def to_transaction_summary(summary: TransactionSummaryResult, card_index: SourceCardIndex) -> TransactionSummary:
    return TransactionSummary(
        items=[to_transaction_item(item, card_index) for item in summary.items],
        total=summary.total,
        count=summary.count,
        average=summary.average,
    )


def to_transaction_draft(payload: TransactionUpsertRequest) -> TransactionDraft:
    return TransactionDraft(
        usage_date=payload.usage_date,
        amount=payload.amount,
        merchant=payload.merchant,
        category=payload.category,
        scope=payload.scope,
        card_id=payload.card_id,
    )


def to_dashboard_summary_item(summary: DashboardSummaryResult) -> DashboardSummaryItem:
    return DashboardSummaryItem(
        scope=summary.scope,
        month=summary.month,
        total=summary.total,
        previous_total=summary.previous_total,
        difference=summary.difference,
        count=summary.count,
        status=summary.status,
    )


def to_dashboard_monthly_summary_item(summary: DashboardMonthlySummaryResult) -> DashboardMonthlySummaryItem:
    return DashboardMonthlySummaryItem(
        month=summary.month,
        shared=to_dashboard_summary_item(summary.shared),
        personal=to_dashboard_summary_item(summary.personal),
    )


def to_category_monthly_total_item(total: CategoryMonthlyTotalResult) -> CategoryMonthlyTotalItem:
    return CategoryMonthlyTotalItem(
        month=total.month,
        scope=total.scope,
        category=total.category,
        amount=total.amount,
        transaction_count=total.transaction_count,
    )
