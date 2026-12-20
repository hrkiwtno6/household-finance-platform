

from __future__ import annotations

from datetime import datetime
from functools import partial
from typing import Callable, Optional
from uuid import uuid4

from src.domain import idempotency
from src.domain.refusals import Refusal
from src.domain.shares import advance_rows
from src.infrastructure.postgres import postgres_connection
from src.modules.payment_flow.repository import PostgresPaymentScheduleRepository
from src.modules.payment_flow.card_index import SourceCardIndex
from src.modules.payment_flow.service import (
    PaymentContext,
    PaymentFlowService,
    context_of_entry,
)
from src.modules.transactions.repository import PostgresTransactionRepository, bundle_rows_remain, stored_row
from src.security.access_context import build_repository_scope
from src.security.authorization_additional import TRANSACTION_NOT_FOUND
from src.security.models import AccessContext


ADVANCE_NOT_FOUND = "Advance not found"


class AdvanceNotFoundError(LookupError):
    pass


class AdvanceSourceNotFoundError(LookupError):
    pass


class AdvanceStateError(RuntimeError):
    pass


class AdvanceTransactionService:
    def __init__(
        self,
        *,
        card_index: SourceCardIndex,
        connection_factory=postgres_connection,
    ):

        self._card_index = card_index
        self._connection_factory = connection_factory


    def register(self, payload, access: AccessContext, *, idempotency_key: str | None = None) -> dict:


        payer_user_id = payload.advance_payer_user_id
        scope = build_repository_scope(access)
        card_index = self._cards()
        with self._connection_factory() as conn:
            repository = PostgresTransactionRepository(conn)


            repository.begin_household_write(access.group_id)
            if idempotency_key is None:
                advance_group_id = f"advance-{uuid4()}"
                row_id = None
            else:
                namespace = {"group_id": access.group_id, "user_id": access.user_id, "key": idempotency_key}
                advance_group_id = idempotency.advance_group_id(**namespace)


                resend_context = context_of_entry(card_index, payload.card_id, payload.usage_date)
                if resend_context is not None:
                    existing = repository.load_advance_bundle(advance_group_id, group_id=access.group_id)
                    if existing is not None:
                        return self._answer_a_resend(conn, existing, payload, resend_context, namespace)
                    if bundle_rows_remain(conn, advance_group_id, group_id=access.group_id):
                        idempotency.refuse_reuse()
                    if stored_row(conn, idempotency.manual_row_id(**namespace), group_id=access.group_id) is not None:
                        idempotency.refuse_reuse()
                row_id = partial(idempotency.advance_row_id, **namespace)
            context = self._open_new_entry(card_index, payload.card_id, payload.usage_date, access, conn=conn)
            members = self._household(conn, access)
            self._require_member(payer_user_id, members)
            rows = self._bundle_rows(
                row_id=row_id,
                advance_group_id=advance_group_id,
                payer_user_id=payer_user_id,
                members=members,
                total_amount=payload.amount,
                access=access,
                source=context.source,
                occurred_at=payload.usage_date,
                merchant=payload.merchant,
                category=payload.category,
            )
            repository.create_advance_bundle(
                advance_group_id=advance_group_id,
                group_id=access.group_id,
                payer_user_id=payer_user_id,
                total_amount=payload.amount,
                member_count=len(members),
                registered_by=access.user_id,
                rows=rows,


                personal_user_id=scope.personal_user_id,
                include_shared=scope.include_shared,
            )
            header = self._header_or_500(repository, advance_group_id, access)


            payer_row = next(
                row for row in rows if row["personal_user_id"] == payer_user_id
            )
            return {**header, "payer_row": {**payer_row, "card_id": context.card_id}}

    @staticmethod
    def _answer_a_resend(conn, header: dict, payload, context, namespace: dict) -> dict:


        payer_row = stored_row(
            conn,
            idempotency.advance_row_id(**namespace, member_user_id=header["payer_user_id"]),
            group_id=namespace["group_id"],
        )
        same = (
            payer_row is not None
            and int(header["total_amount"]) == payload.amount
            and header["payer_user_id"] == payload.advance_payer_user_id
            and payer_row.get("advance_group_id") == header["advance_group_id"]
            and payer_row.get("source") == context.source
            and idempotency.same_usage_date(payer_row["occurred_at"], payload.usage_date)
            and payer_row["merchant_name"] == payload.merchant
            and payer_row.get("category") == payload.category
        )
        if not same:
            idempotency.refuse_reuse()
        return {**header, "payer_row": {**payer_row, "card_id": context.card_id}}

    def convert(self, transaction_id: str, payload, access: AccessContext) -> dict:


        card_index = self._cards()
        with self._connection_factory() as conn:
            repository = PostgresTransactionRepository(conn)


            repository.begin_household_write(access.group_id)
            source = repository.get_by_transaction_id(
                transaction_id, **build_repository_scope(access).as_kwargs()
            )


            if source is None or source.deleted:
                raise AdvanceSourceNotFoundError(TRANSACTION_NOT_FOUND)
            if not str(source.transaction_id or "").startswith("manual-"):
                raise Refusal("advance_needs_manual_row")
            if source.advance_group_id is not None:
                raise Refusal("advance_already")
            if source.usage_date is None:
                raise Refusal("usage_date_missing")
            context = self._row_open(conn, card_index, source.source, source.usage_date, access)
            members = self._household(conn, access)
            self._require_member(payload.payer_user_id, members)
            advance_group_id = f"advance-{uuid4()}"
            rows = self._bundle_rows(
                advance_group_id=advance_group_id,
                payer_user_id=payload.payer_user_id,
                members=members,
                total_amount=int(source.amount),
                access=access,
                source=context.source,
                occurred_at=source.usage_date,
                merchant=source.merchant,
                category=source.category,
            )
            scope = build_repository_scope(access)
            repository.create_advance_bundle(
                advance_group_id=advance_group_id,
                group_id=access.group_id,
                payer_user_id=payload.payer_user_id,
                total_amount=int(source.amount),
                member_count=len(members),
                registered_by=access.user_id,
                rows=rows,
                source_transaction_id=transaction_id,
                source_amount=int(source.amount),
                personal_user_id=scope.personal_user_id,
                include_shared=scope.include_shared,
            )
            return self._header_or_500(repository, advance_group_id, access)


    def revert(self, advance_group_id: str, access: AccessContext) -> dict:
        card_index = self._cards()
        with self._connection_factory() as conn:
            repository = PostgresTransactionRepository(conn)

            repository.begin_household_write(access.group_id)
            header = self._header_or_404(repository, advance_group_id, access)
            self._ensure_bundle_period_open(conn, card_index, repository, header, access)
            repository.revert_advance_bundle(
                advance_group_id=advance_group_id,
                group_id=access.group_id,
                header=header,
                new_transaction_id=f"manual-{uuid4()}",
            )
            return {**header, "row_count": 0}

    def cancel(self, advance_group_id: str, access: AccessContext) -> dict:
        card_index = self._cards()
        with self._connection_factory() as conn:
            repository = PostgresTransactionRepository(conn)

            repository.begin_household_write(access.group_id)
            header = self._header_or_404(repository, advance_group_id, access)
            self._ensure_bundle_period_open(conn, card_index, repository, header, access)
            repository.cancel_advance_bundle(
                advance_group_id=advance_group_id,
                group_id=access.group_id,
                header=header,
            )
            return {**header, "row_count": 0}


    def _bundle_rows(
        self,
        *,
        row_id: Callable[..., str] | None = None,
        advance_group_id: str,
        payer_user_id: str,
        members: list[dict],
        total_amount: int,
        access: AccessContext,
        source: str,
        occurred_at: datetime,
        merchant: str,
        category: str | None,
    ) -> list[dict]:
        shares = advance_rows(total_amount, [member["user_id"] for member in members], payer_user_id)
        if not shares:
            raise Refusal("advance_nothing_owed")
        rows = []
        for user_id, amount in shares:
            transaction_id = row_id(member_user_id=user_id) if row_id else f"manual-{uuid4()}"
            rows.append(
                {
                    "transaction_id": transaction_id,
                    "message_id": transaction_id,
                    "source": source,
                    "source_record_id": transaction_id,
                    "occurred_at": occurred_at,
                    "amount": amount,
                    "merchant_name": merchant,
                    "merchant_normalized": merchant.upper(),
                    "category": category,
                    "category_source": "manual",
                    "needs_review": False,


                    "scope": "personal",
                    "personal_user_id": user_id,
                    "group_id": access.group_id,
                    "advance_group_id": advance_group_id,
                    "advance_payer_user_id": payer_user_id,
                    "deleted": False,
                }
            )
        return rows

    def _household(self, conn, access: AccessContext) -> list[dict]:
        members = PostgresPaymentScheduleRepository(conn).list_active_group_members(
            group_id=access.group_id
        )
        if not members:
            raise AdvanceStateError("the household has no active member")
        return members

    @staticmethod
    def _require_member(payer_user_id: str, members: list[dict]) -> None:


        if payer_user_id not in {member["user_id"] for member in members}:
            raise Refusal("payer_not_member")

    def _cards(self) -> SourceCardIndex:
        return self._card_index

    def _payment_flow(self, conn, card_index: SourceCardIndex) -> PaymentFlowService:
        return PaymentFlowService(card_index=card_index, conn=conn)


    def _open_new_entry(
        self, card_index: SourceCardIndex, card_id: Optional[str], usage_date: datetime, access: AccessContext, *, conn
    ) -> PaymentContext:


        return self._payment_flow(conn, card_index).open_new_entry(card_id, usage_date, group_id=access.group_id)

    def _row_open(
        self, conn, card_index: SourceCardIndex, stored_source: Optional[str], usage_date: datetime, access: AccessContext
    ) -> PaymentContext:
        return self._payment_flow(conn, card_index).ensure_row_open(
            stored_source, usage_date, group_id=access.group_id
        )

    def _ensure_bundle_period_open(
        self, conn, card_index: SourceCardIndex, repository, header: dict, access: AccessContext
    ) -> None:


        described = repository.describe_advance_bundle(
            header["advance_group_id"], group_id=access.group_id
        )
        if described is None:


            raise AdvanceStateError("the advance has a header but no rows")
        self._row_open(conn, card_index, described.get("source"), described["usage_date"], access)

    def _header_or_404(self, repository, advance_group_id: str, access: AccessContext) -> dict:
        header = repository.load_advance_bundle(advance_group_id, group_id=access.group_id)
        if header is None:
            raise AdvanceNotFoundError(ADVANCE_NOT_FOUND)
        return header

    def _header_or_500(self, repository, advance_group_id: str, access: AccessContext) -> dict:
        header = repository.load_advance_bundle(advance_group_id, group_id=access.group_id)
        if header is None:
            raise AdvanceStateError("the advance was written but cannot be read back")
        return header
