from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Optional
from uuid import uuid4

from psycopg2.extras import RealDictCursor

from src.domain import idempotency
from src.domain.refusals import Refusal
from src.infrastructure.postgres import postgres_connection
from src.modules.payment_flow.card_index import SourceCardIndex
from src.modules.payment_flow.paid_months import REFUSE_NEW_ROWS, PaidMonthRule
from src.modules.payment_flow.service import (
    CardChange,
    PaymentContext,
    PaymentFlowService,
    context_of_entry,
    payment_context,
)
from src.modules.transactions.repository import (
    PostgresTransactionRepository,
    bundle_rows_remain,
    stored_row,
)
from src.security.access_context import build_repository_scope
from src.security.authorization_additional import TransactionNotVisibleError, require_transaction_access
from src.security.models import AccessContext


MANUAL_TRANSACTION_NOT_FOUND = "Manual transaction not found"


class ManualTransactionNotFoundError(LookupError):
    pass


@dataclass(frozen=True)
class ManualTransactionServiceResult:
    payload: dict


class ManualTransactionService:


    def __init__(
        self,
        *,
        card_index: SourceCardIndex,
        repository_factory=PostgresTransactionRepository,
        connection_factory=postgres_connection,
    ):


        self._card_index = card_index
        self._repository_factory = repository_factory
        self._connection_factory = connection_factory

    def create_transaction(self, payload, access: AccessContext, *, idempotency_key: str | None = None) -> dict:
        key = idempotency.checked_key(idempotency_key)
        if getattr(payload, "is_advance", False):


            from src.modules.advance_transactions.service import AdvanceTransactionService

            registered = AdvanceTransactionService(
                card_index=self._card_index
            ).register(payload, access, idempotency_key=key)
            return manual_transaction_response(registered["payer_row"])
        with self._repository_context() as repository:


            repository.begin_household_write(access.group_id)
            if key is None:
                transaction_id = f"manual-{uuid4()}"
            else:
                transaction_id = idempotency.manual_row_id(group_id=access.group_id, user_id=access.user_id, key=key)


                resend_context = context_of_entry(self._card_index, payload.card_id, payload.usage_date)
                if resend_context is not None:
                    existing = stored_row(repository.conn, transaction_id, group_id=access.group_id)
                    if existing is not None:
                        return self._answer_a_resend(existing, payload, resend_context)

                    bundle = idempotency.advance_group_id(group_id=access.group_id, user_id=access.user_id, key=key)
                    if bundle_rows_remain(repository.conn, bundle, group_id=access.group_id):
                        idempotency.refuse_reuse()
            context = self._open_new_entry(payload.card_id, payload.usage_date, access, conn=repository.conn)
            created = {
                "transaction_id": transaction_id,
                "message_id": transaction_id,
                "source": context.source,
                "source_record_id": transaction_id,
                "occurred_at": payload.usage_date,
                "amount": payload.amount,
                "merchant_name": payload.merchant,
                "merchant_normalized": payload.merchant.upper(),
                "category": payload.category,
                "category_source": "manual",
                "needs_review": False,
                "scope": payload.scope,
                "personal_user_id": access.user_id,
                "group_id": access.group_id,
                "card_id": context.card_id,
                "payment_id": context.payment_id,
                "is_manual": True,
                "manual_revision": 1,
                "manual_fields": ["usage_date", "amount", "merchant"],
                "last_changed_fields": [],
                "deleted": False,
            }


            repository.sync_projection_rows(
                [created], paid_months=PaidMonthRule(self._card_index, REFUSE_NEW_ROWS),
            )
            return manual_transaction_response(created)

    @staticmethod
    def _answer_a_resend(existing: dict, payload, context: PaymentContext) -> dict:
        same = (
            existing.get("advance_group_id") is None
            and existing.get("source") == context.source
            and idempotency.same_usage_date(_as_datetime(existing["occurred_at"]), payload.usage_date)
            and int(existing["amount"]) == payload.amount
            and existing["merchant_name"] == payload.merchant
            and existing.get("category") == payload.category
            and existing.get("scope") == payload.scope
        )
        if not same:
            idempotency.refuse_reuse()
        return manual_transaction_response({**existing, "card_id": context.card_id, "payment_id": context.payment_id})

    def get_transaction(self, transaction_id: str, access: AccessContext) -> dict:
        with self._repository_context() as repository:
            self._ensure_transaction_access(repository, transaction_id, access)
            row = self._postgres_manual_transaction_or_404(repository, transaction_id)
        card = self._card_index.card_or_none(row.get("source"))


        return manual_transaction_response({**row, "card_id": card.card_id if card is not None else None})

    def get_transaction_history(self, transaction_id: str, access: AccessContext) -> list[dict]:
        with self._repository_context() as repository:
            self._ensure_transaction_access(repository, transaction_id, access)
            self._postgres_manual_transaction_or_404(repository, transaction_id, include_deleted=True)
        return []

    def update_transaction(self, transaction_id: str, payload, access: AccessContext) -> dict:
        changes = payload.model_dump(exclude_unset=True)


        with self._repository_context() as repository:


            repository.begin_household_write(access.group_id)
            self._ensure_transaction_access(repository, transaction_id, access)
            current = self._postgres_manual_transaction_or_404(repository, transaction_id)
            target_usage_date = changes.get("usage_date", _as_datetime(current["occurred_at"]))
            change: CardChange = self._payment_flow_service(conn=repository.conn).ensure_change_allowed(
                current.get("source"),
                _as_datetime(current["occurred_at"]),
                changes.get("card_id"),
                target_usage_date,
                manual=True,
                group_id=access.group_id,
            )
            context = payment_context(change.target, target_usage_date)


            source = change.source if change.source is not None else current.get("source")
            written = repository.update_manual_transaction(
                transaction_id,
                usage_date=target_usage_date,
                amount=int(changes.get("amount", current["amount"])),
                merchant=changes.get("merchant", current["merchant_name"]),
                category=changes.get("category", current.get("category")),


                scope=changes.get("scope"),
                source=source,
                **build_repository_scope(access).as_kwargs(),
            )
        if not written:
            raise ManualTransactionNotFoundError(MANUAL_TRANSACTION_NOT_FOUND)
        updated = {**current, **self._to_storage_changes(changes)}
        updated.update({"card_id": context.card_id, "payment_id": context.payment_id, "source": source})
        updated["manual_revision"] = int(current.get("manual_revision", 1)) + 1
        updated["last_changed_fields"] = sorted(changes)
        return manual_transaction_response(updated)

    def delete_transaction(self, transaction_id: str, access: AccessContext) -> dict:
        with self._repository_context() as repository:


            repository.begin_household_write(access.group_id)
            self._ensure_transaction_access(repository, transaction_id, access)
            current = self._postgres_manual_transaction_or_404(repository, transaction_id)
            self._refuse_one_row_of_an_advance(current)
            context = self._payment_flow_service(conn=repository.conn).ensure_row_open(
                current.get("source"), _as_datetime(current["occurred_at"]), group_id=access.group_id
            )
            deleted_at = repository.delete_manual_transaction(
                transaction_id,
                **build_repository_scope(access).as_kwargs(),
            )
        if deleted_at is None:
            raise ManualTransactionNotFoundError(MANUAL_TRANSACTION_NOT_FOUND)
        return manual_transaction_response({
            **current,
            "card_id": context.card_id,
            "payment_id": context.payment_id,
            "deleted": True,
            "deleted_at": deleted_at,
        })

    @staticmethod
    def _refuse_one_row_of_an_advance(row: dict) -> None:


        if row.get("advance_group_id"):
            raise Refusal("advance_whole_only")

    @staticmethod
    def _postgres_manual_transaction_or_404(repository, transaction_id: str, include_deleted: bool = False) -> dict:
        cursor = repository.conn.cursor(cursor_factory=RealDictCursor)
        cursor.execute(
            """
            SELECT transaction_id, message_id, source, source_record_id,
                   usage_date AS occurred_at, amount, merchant AS merchant_name,
                   merchant_normalized, category, category_source, needs_review,
                   scope, personal_user_id, group_id,
                   COALESCE(deleted,FALSE) AS deleted, deleted_at, deletion_reason,
                   created_at, advance_group_id, advance_payer_user_id
            FROM transaction_details
            WHERE transaction_id = %s
              AND transaction_id LIKE 'manual-%%'
            """,
            (transaction_id,),
        )
        row = cursor.fetchone()
        if row is None or (row.get("deleted") and not include_deleted):
            raise ManualTransactionNotFoundError(MANUAL_TRANSACTION_NOT_FOUND)
        result = dict(row)
        result.update({
            "is_manual": True,
            "manual_revision": 1,
            "manual_fields": ["usage_date", "amount", "merchant"],
            "last_changed_fields": [],
        })
        return result

    @staticmethod
    def _ensure_transaction_access(repository, transaction_id: str, access: AccessContext) -> None:

        try:
            require_transaction_access(
                repository,
                access,
                transaction_id=transaction_id,
            )
        except TransactionNotVisibleError as exc:


            raise ManualTransactionNotFoundError(MANUAL_TRANSACTION_NOT_FOUND) from exc

    def _open_new_entry(
        self, card_id: Optional[str], usage_date: datetime, access: AccessContext, *, conn
    ) -> PaymentContext:


        return self._payment_flow_service(conn=conn).open_new_entry(card_id, usage_date, group_id=access.group_id)

    def _payment_flow_service(self, *, conn) -> PaymentFlowService:


        return PaymentFlowService(card_index=self._card_index, conn=conn)


    @contextmanager
    def _repository_context(self):
        with self._connection_factory() as conn:
            yield self._repository_factory(conn)

    @staticmethod
    def _to_storage_changes(changes: dict) -> dict:
        mapped = dict(changes)
        if "usage_date" in mapped:
            mapped["occurred_at"] = mapped.pop("usage_date").isoformat()
        if "merchant" in mapped:
            mapped["merchant_name"] = mapped.pop("merchant")
        if "amount" in mapped:
            mapped["amount"] = str(mapped["amount"])
        return mapped


class ManualTransactionConflictError(ValueError):
    pass


def _as_datetime(value: datetime | str) -> datetime:

    return value if isinstance(value, datetime) else datetime.fromisoformat(value)


def manual_transaction_response(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "transaction_id": row["transaction_id"],
        "card_id": row.get("card_id"),
        "payment_id": row.get("payment_id"),
        "usage_date": row["occurred_at"],
        "amount": int(row["amount"]),
        "merchant": row["merchant_name"],
        "category": row.get("category"),
        "scope": row.get("scope"),
        "source": row.get("source", "manual_dashboard_v1"),
        "is_manual": True,
        "manual_revision": int(row.get("manual_revision", 1)),
        "manual_fields": row.get("manual_fields", ["usage_date", "amount", "merchant"]),
        "last_changed_fields": row.get("last_changed_fields", []),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at", row.get("created_at")),
        "deleted": bool(row.get("deleted", False)),
        "deleted_at": row.get("deleted_at"),
        "advance_group_id": row.get("advance_group_id"),
        "advance_payer_user_id": row.get("advance_payer_user_id"),
    }
