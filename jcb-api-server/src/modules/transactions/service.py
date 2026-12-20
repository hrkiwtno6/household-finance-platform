from __future__ import annotations

from contextlib import contextmanager
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime

from src.domain.calendar_months import month_text, shift_month
from src.domain.refusals import Refusal
from src.infrastructure.finance_platform_client import FinancePlatformClient
from src.infrastructure import clock
from src.infrastructure.postgres import postgres_connection
from src.modules.classification_config import EXPENSE_FALLBACK
from src.modules.payment_flow.card_index import SourceCardIndex
from src.modules.payment_flow.service import PaymentFlowService, is_manual_transaction_id
from src.modules.transactions.models import CategoryMonthlyTotalResult, MerchantLearning, Transaction, TransactionDraft, TransactionSummaryResult, DashboardSummaryResult, DashboardMonthlySummaryResult
from src.modules.transactions.repository import (
    PostgresTransactionRepository,
    RefileRowNotFoundError,
    TransactionRepository,
)
from src.security.access_context import build_partner_repository_scope, build_repository_scope
from src.security.authorization_additional import TRANSACTION_NOT_FOUND, TransactionNotVisibleError, require_transaction_access
from src.security.models import AccessContext, PartnerRowsNotVisibleError

class TransactionNotFoundError(LookupError):
    pass


class TransactionWriteMissedError(RuntimeError):
    pass


class TransactionUnsupportedError(RuntimeError):
    pass

def _refuse_unwritable_row(current: Transaction) -> None:


    if current.deleted:
        raise TransactionNotFoundError(TRANSACTION_NOT_FOUND)
    if current.advance_group_id:
        raise Refusal("advance_row_locked")
    if current.usage_date is None:
        raise Refusal("usage_date_missing")


def _row_may_be_learned(row: Transaction, access: AccessContext) -> bool:


    if not row.transaction_id or is_manual_transaction_id(row.transaction_id):
        return False
    try:
        _refuse_unwritable_row(row)
    except (TransactionNotFoundError, Refusal):
        return False
    return row.scope == "shared" or row.personal_user_id == access.user_id


def _learning_key(merchant_key, merchant_name: str | None) -> str:


    return merchant_key(merchant_name) if merchant_name else ""


def _payment_flow(conn, card_index: SourceCardIndex) -> PaymentFlowService:


    return PaymentFlowService(card_index=card_index, conn=conn)


class TransactionService:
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

    def get_summary(
        self,
        *,
        scope: str | None,
        month: date | None,
        access: AccessContext,
        owner: str = "me",
    ) -> TransactionSummaryResult:
        access_scope = self._scope_for(access, owner)

        own_ledger = owner in ("me", access.user_id)
        with self._repository_context() as (repository, conn):
            use_case = TransactionUseCase(repository)
            summary = use_case.get_summary(
                scope=scope,
                month=month,
                viewer_user_id=access.user_id,
                **access_scope.as_kwargs(),
            )
            candidates = [
                item.transaction_id for item in summary.items
                if own_ledger and access.group_id and _row_may_be_learned(item, access)
            ]
            names = repository.imported_merchant_names(candidates, group_id=access.group_id) if candidates else {}
        return self._mark_learnable_rows(summary, names)

    def _mark_learnable_rows(self, summary: TransactionSummaryResult, names: dict[str, str]) -> TransactionSummaryResult:


        if not names:
            return summary
        merchant_key = self._finance_platform_factory().merchant_key_function()
        learnable = {transaction_id for transaction_id, name in names.items() if _learning_key(merchant_key, name)}
        if not learnable:
            return summary
        return replace(
            summary,
            items=[
                replace(item, merchant_learnable=True) if item.transaction_id in learnable else item
                for item in summary.items
            ],
        )

    def get_dashboard_summary(
        self,
        *,
        scope: str,
        month: date,
        access: AccessContext,
        owner: str = "me",
    ) -> DashboardSummaryResult:
        access_scope = self._scope_for(access, owner)
        with self._repository_context() as (repository, conn):
            use_case = TransactionUseCase(repository)
            return use_case.get_dashboard_summary(
                scope=scope,
                month=month,
                **access_scope.as_kwargs(),
            )

    def get_dashboard_summaries(
        self,
        *,
        months: list[date],
        access: AccessContext,
        owner: str = "me",
    ) -> list[DashboardMonthlySummaryResult]:
        access_scope = self._scope_for(access, owner)
        with self._repository_context() as (repository, conn):
            use_case = TransactionUseCase(repository)
            return use_case.get_dashboard_summaries(
                months,
                **access_scope.as_kwargs(),
            )

    def get_category_monthly_totals(
        self,
        *,
        months: list[date],
        access: AccessContext,
        owner: str = "me",
    ) -> list[CategoryMonthlyTotalResult]:
        access_scope = self._scope_for(access, owner)
        with self._repository_context() as (repository, conn):
            use_case = TransactionUseCase(repository)
            return use_case.get_category_monthly_totals(
                months,
                **access_scope.as_kwargs(),
            )

    def get_update_request(self, *, idempotency_key: str, access: AccessContext) -> dict:
        raise TransactionNotFoundError("Update request not found")

    def update_transaction(
        self,
        row_id: int,
        draft: TransactionDraft,
        access: AccessContext,
        *,
        idempotency_key: str | None = None,
        expected_revision: int | None = None,
        card_index: SourceCardIndex,
    ) -> Transaction:


        with self._repository_context() as (repository, conn):
            self._lock_household(repository, access)
            current = self._get_transaction_by_id(repository, row_id, access)
            transaction_id = self._require_transaction_id(current)
            draft = self._checked_draft(_payment_flow(conn, card_index), current, draft, access)
            self._apply_postgres_update(repository, transaction_id, draft, access)
            return self._read_back(repository, access, draft=draft, row_id=row_id)

    def update_override_by_row_id(
        self,
        row_id: int,
        draft: TransactionDraft,
        access: AccessContext,
        *,
        idempotency_key: str | None = None,
        expected_revision: int | None = None,
        card_index: SourceCardIndex,
    ) -> str:
        with self._repository_context() as (repository, conn):
            self._lock_household(repository, access)
            current = self._get_transaction_by_id(repository, row_id, access)
            transaction_id = self._require_transaction_id(current)
            draft = self._checked_draft(_payment_flow(conn, card_index), current, draft, access)
            self._apply_postgres_update(repository, transaction_id, draft, access)
            return transaction_id

    def update_override_by_transaction_id(
        self,
        transaction_id: str,
        draft: TransactionDraft,
        access: AccessContext,
        *,
        idempotency_key: str | None = None,
        expected_revision: int | None = None,
        card_index: SourceCardIndex,
        remember_for_merchant: bool = False,
    ) -> str:


        merchant_key = self._finance_platform_factory().merchant_key_function() if remember_for_merchant else None
        with self._repository_context() as (repository, conn):
            self._lock_household(repository, access)
            current = self._get_transaction_by_transaction_id(repository, transaction_id, access)
            draft = self._checked_draft(_payment_flow(conn, card_index), current, draft, access)
            learning = (
                None if merchant_key is None
                else self._merchant_learning(repository, transaction_id, draft, access, merchant_key)
            )
            self._apply_postgres_update(repository, transaction_id, draft, access, learning=learning)
            self._read_back(repository, access, draft=draft, transaction_id=transaction_id)
            return transaction_id

    @staticmethod
    def _merchant_learning(repository, transaction_id: str, draft: TransactionDraft, access: AccessContext, merchant_key) -> MerchantLearning:


        if (
            not draft.category
            or draft.category == EXPENSE_FALLBACK
            or not repository.category_is_active(access.group_id, draft.category)
        ):
            raise Refusal("category_invalid")
        merchant_name = repository.imported_merchant_name(transaction_id, group_id=access.group_id)
        key = _learning_key(merchant_key, merchant_name)
        if not key:
            raise Refusal("merchant_not_learnable")
        return MerchantLearning(
            group_id=access.group_id,
            merchant_key=key,
            category=draft.category,
            merchant_name=merchant_name,
            actor_user_id=access.user_id,
        )

    def update_settlement_override_by_transaction_id(
        self,
        transaction_id: str,
        override: str | None,
        access: AccessContext,
        *,
        card_index: SourceCardIndex,
    ) -> str:


        with self._repository_context() as (repository, conn):
            self._lock_household(repository, access)
            current = self._get_transaction_by_transaction_id(repository, transaction_id, access)
            _refuse_unwritable_row(current)


            _payment_flow(conn, card_index).ensure_row_open(
                current.source, current.usage_date, group_id=access.group_id,
            )
            updated = repository.set_settlement_override(
                transaction_id,
                override,
                **build_repository_scope(access).as_kwargs(),
            )
            if updated != 1:
                raise TransactionWriteMissedError("the settlement override reached no row")
            return transaction_id

    def update_overrides_by_transaction_id(
        self,
        items: list[tuple[str, TransactionDraft]],
        access: AccessContext,
        *,
        card_index: SourceCardIndex,
    ) -> list[str]:


        transaction_ids = [transaction_id for transaction_id, _ in items]
        if len(set(transaction_ids)) != len(transaction_ids):
            raise Refusal("duplicate_in_request")

        with self._repository_context() as (repository, conn):
            self._lock_household(repository, access)
            payment_flow = _payment_flow(conn, card_index)
            paid_marks = payment_flow.get_statuses(access.group_id)
            checked = [
                (
                    transaction_id,
                    self._checked_draft(
                        payment_flow,
                        self._get_transaction_by_transaction_id(repository, transaction_id, access),
                        draft,
                        access,
                        statuses=paid_marks,
                    ),
                )
                for transaction_id, draft in items
            ]


            repository.apply_transaction_updates(
                checked,
                **build_repository_scope(access).as_kwargs(),
            )
            for transaction_id, draft in checked:
                self._read_back(repository, access, draft=draft, transaction_id=transaction_id)
            return transaction_ids

    def refile(
        self,
        moves: list[tuple[str, str | None, str, str, str | None]],
        access: AccessContext,
        *,
        card_index: SourceCardIndex,
    ) -> list[dict]:


        members = {access.user_id, *access.readable_personal_user_ids}
        for _, _, _, to_scope, to_owner in moves:
            if to_scope == "personal" and to_owner not in members:
                raise PartnerRowsNotVisibleError()
        if not access.group_id:
            raise PartnerRowsNotVisibleError()


        with self._repository_context() as (repository, conn):


            repository.begin_household_write(access.group_id)
            payment_flow = _payment_flow(conn, card_index)
            paid_marks = payment_flow.get_statuses(access.group_id)

            def ensure_period_open(source, usage_date) -> None:

                if usage_date is None:
                    raise Refusal("usage_date_missing")
                payment_flow.ensure_row_open(
                    source, usage_date, group_id=access.group_id, statuses=paid_marks,
                )

            try:
                return repository.refile_rows(
                    moves,
                    actor_user_id=access.user_id,
                    group_id=access.group_id,
                    reachable_owner_ids=sorted(members),
                    include_shared=access.display.show_shared,
                    ensure_period_open=ensure_period_open,
                )
            except RefileRowNotFoundError as exc:
                raise TransactionNotFoundError(TRANSACTION_NOT_FOUND) from exc

    @staticmethod
    def _lock_household(repository, access: AccessContext) -> None:


        if not access.group_id:
            raise TransactionNotFoundError(TRANSACTION_NOT_FOUND)
        repository.begin_household_write(access.group_id)

    @staticmethod
    def _checked_draft(
        payment_flow: PaymentFlowService,
        current: Transaction,
        draft: TransactionDraft,
        access: AccessContext,
        *,
        statuses: list[dict] | None = None,
    ) -> TransactionDraft:


        _refuse_unwritable_row(current)
        change = payment_flow.ensure_change_allowed(
            current.source,
            current.usage_date,
            draft.card_id,
            draft.usage_date,
            manual=is_manual_transaction_id(current.transaction_id),
            group_id=access.group_id,
            statuses=statuses,
        )
        return draft if change.source is None else replace(draft, source=change.source)

    @staticmethod
    def _apply_postgres_update(
        repository, transaction_id: str, draft: TransactionDraft, access: AccessContext, *, learning: MerchantLearning | None = None,
    ) -> None:


        extra = {} if learning is None else {"learning": learning}
        repository.apply_transaction_update(
            transaction_id=transaction_id,
            draft=draft,
            **build_repository_scope(access).as_kwargs(),
            **extra,
        )

    @contextmanager
    def _repository_context(self):


        with self._connection_factory() as conn:
            yield self._repository_factory(conn), conn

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

    @staticmethod
    def _get_transaction_by_transaction_id(
        repository,
        transaction_id: str,
        access: AccessContext,
    ) -> Transaction:
        try:
            return require_transaction_access(repository, access, transaction_id=transaction_id)
        except TransactionNotVisibleError as exc:
            raise TransactionNotFoundError(TRANSACTION_NOT_FOUND) from exc

    @staticmethod
    def _read_back(
        repository,
        access: AccessContext,
        *,
        draft: TransactionDraft,
        row_id: int | None = None,
        transaction_id: str | None = None,
    ) -> Transaction:


        try:
            return require_transaction_access(repository, access, row_id=row_id, transaction_id=transaction_id)
        except TransactionNotVisibleError as exc:
            if draft.scope == "shared" and not build_repository_scope(access).include_shared:
                raise TransactionNotFoundError(TRANSACTION_NOT_FOUND) from exc
            raise TransactionWriteMissedError("the written row could not be read back") from exc

    @staticmethod
    def _scope_for(access: AccessContext, owner: str):


        if owner in ("me", access.user_id):
            return build_repository_scope(access)
        return build_partner_repository_scope(access, owner)

    @staticmethod
    def _require_transaction_id(transaction: Transaction) -> str:
        if not transaction.transaction_id:
            raise TransactionNotFoundError(TRANSACTION_NOT_FOUND)
        return transaction.transaction_id


class TransactionUseCase:
    def __init__(self, repository: TransactionRepository):
        self.repository = repository

    def name_who_registered_each_advance(self, items, *, group_id: str | None, viewer_user_id: str | None = None):


        if group_id is None:
            return items
        bundles = {item.advance_group_id for item in items if item.advance_group_id}
        if not bundles:
            return items
        registered_by = self.repository.registered_by_for_advance_groups(bundles, group_id=group_id)
        breakdowns = (
            self.repository.advance_breakdowns_for_viewer(
                bundles, group_id=group_id, viewer_user_id=viewer_user_id
            )
            if viewer_user_id
            else {}
        )
        if not registered_by and not breakdowns:
            return items
        return [
            replace(
                item,
                advance_registered_by=registered_by.get(item.advance_group_id),
                advance_total=breakdowns.get(item.advance_group_id, {}).get("total"),
                advance_members=breakdowns.get(item.advance_group_id, {}).get("members"),
            )
            if item.advance_group_id
            else item
            for item in items
        ]

    def get_summary(
        self,
        *,
        scope: str | None = None,
        month: date | None = None,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
        viewer_user_id: str | None = None,
    ) -> TransactionSummaryResult:
        items = self.repository.list_all(
            scope=scope,
            month=month,
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            include_shared=include_shared,
        )
        items = self.name_who_registered_each_advance(
            items, group_id=shared_group_id, viewer_user_id=viewer_user_id
        )
        total = sum(item.amount for item in items)
        average = total // len(items) if items else 0
        return TransactionSummaryResult(
            items=items,
            total=total,
            count=len(items),
            average=average,
        )

    def get_dashboard_summary(
        self,
        *,
        scope: str,
        month: date,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> DashboardSummaryResult:
        result = self.get_dashboard_summaries(
            [month],
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            include_shared=include_shared,
        )[0]
        return result.shared if scope == "shared" else result.personal

    def get_category_monthly_totals(
        self,
        months: list[date],
        *,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> list[CategoryMonthlyTotalResult]:


        if not months:
            return []

        ordered_months = sorted({month.replace(day=1) for month in months})
        wanted = {month_text(month) for month in ordered_months}
        rows = self.repository.list_category_monthly_totals_between(
            start_month=ordered_months[0],
            end_month=ordered_months[-1],
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            include_shared=include_shared,
        )
        results: list[CategoryMonthlyTotalResult] = []
        for row in rows:
            month_key = month_text(row["month"])
            if month_key not in wanted:
                continue
            results.append(
                CategoryMonthlyTotalResult(
                    month=month_key,
                    scope=row["scope"],
                    category=row["category"],
                    amount=int(row["amount"]),
                    transaction_count=int(row["transaction_count"]),
                )
            )
        return results

    def get_dashboard_summaries(
        self,
        months: list[date],
        *,
        personal_user_id: str | None = None,
        shared_group_id: str | None = None,
        include_shared: bool,
    ) -> list[DashboardMonthlySummaryResult]:
        if not months:
            return []

        ordered_months = sorted({month.replace(day=1) for month in months})
        first_month = ordered_months[0]
        last_month = ordered_months[-1]

        previous_of_first = self._previous_month(first_month) or first_month
        monthly_scope_totals: dict[str, dict[str, int]] = defaultdict(lambda: {"shared": 0, "personal": 0})
        monthly_scope_counts: dict[str, dict[str, int]] = defaultdict(lambda: {"shared": 0, "personal": 0})
        monthly_rows = self.repository.list_monthly_cashflow_between(
            start_month=previous_of_first,
            end_month=last_month,
            personal_user_id=personal_user_id,
            shared_group_id=shared_group_id,
            include_shared=include_shared,
        )
        for row in monthly_rows:
            if row["scope"] not in {"shared", "personal"}:
                continue
            month_key = month_text(row["month"])
            monthly_scope_totals[month_key][row["scope"]] += row["amount"]
            monthly_scope_counts[month_key][row["scope"]] += row["transaction_count"]

        current_month_start = self._current_month_start()
        results: list[DashboardMonthlySummaryResult] = []
        for month in ordered_months:
            month_key = month_text(month)
            previous = self._previous_month(month)
            previous_key = month_text(previous) if previous is not None else None
            results.append(
                DashboardMonthlySummaryResult(
                    month=month_key,
                    shared=self._build_dashboard_summary(
                        scope="shared",
                        month_key=month_key,
                        previous_key=previous_key,
                        current_month_start=current_month_start,
                        totals=monthly_scope_totals,
                        counts=monthly_scope_counts,
                    ),
                    personal=self._build_dashboard_summary(
                        scope="personal",
                        month_key=month_key,
                        previous_key=previous_key,
                        current_month_start=current_month_start,
                        totals=monthly_scope_totals,
                        counts=monthly_scope_counts,
                    ),
                )
            )
        return results

    @staticmethod
    def _previous_month(month: date) -> date | None:
        return shift_month(month, -1)

    @staticmethod
    def _current_month_start() -> date:


        return clock.month_start()

    @staticmethod
    def _build_dashboard_summary(
        *,
        scope: str,
        month_key: str,
        previous_key: str | None,
        current_month_start: date,
        totals: dict[str, dict[str, int]],
        counts: dict[str, dict[str, int]],
    ) -> DashboardSummaryResult:
        total = totals[month_key][scope]
        previous_total = totals[previous_key][scope]
        status = "pending" if date.fromisoformat(f"{month_key}-01") >= current_month_start else "confirmed"
        return DashboardSummaryResult(
            scope=scope,
            month=month_key,
            total=total,
            previous_total=previous_total,
            difference=total - previous_total,
            count=counts[month_key][scope],
            status=status,
        )
