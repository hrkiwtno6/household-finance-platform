from __future__ import annotations

import re
from datetime import date
from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException

from src.domain.refusals import Refusal
from src.infrastructure.household_write_lock import LedgerBusyError
from src.infrastructure.postgres import DatabaseConfigurationError, postgres_connection
from src.modules.payment_flow.card_index import SourceCardIndex, get_source_card_index
from src.domain.calendar_months import OutsideCalendarError
from src.modules.payment_flow.schedule_service import PaymentRequestError, PaymentScheduleService
from src.modules.transactions.mappers import (
    to_category_monthly_total_item,
    to_dashboard_monthly_summary_item,
    to_dashboard_summary_item,
    to_transaction_draft,
    to_transaction_item,
    to_transaction_summary,
)
from src.modules.transactions.schemas import (
    CategoryMonthlyTotalItem,
    DashboardMonthlySummaryItem,
    DashboardSummaryItem,
    OverrideBulkSaveResponse,
    OverrideSaveResponse,
    RefileRequest,
    RefileResponse,
    RefileResultItem,
    SettlementOverrideRequest,
    TransactionItem,
    TransactionOverrideBulkRequest,
    TransactionSummary,
    TransactionOverrideRequest,
    TransactionUpsertRequest,
)
from src.modules.transactions.payment_detail import list_payment_transactions
from src.modules.transactions.service import (
    TransactionNotFoundError,
    TransactionService,
    TransactionUnsupportedError,
)
from src.presentation.server_errors import DATABASE_NOT_CONFIGURED, server_error
from src.security.authorization_additional import TRANSACTION_NOT_FOUND
from src.security.dependencies import build_access_context, build_group_access_context
from src.security.models import PARTNER_ROWS_NOT_VISIBLE, AccessContext, PartnerRowsNotVisibleError
from src.security.request_text import StorableTextRoute

router = APIRouter(route_class=StorableTextRoute, tags=["transactions"])

NOT_SUPPORTED = "this operation is not supported"


PAYMENT_ID_NOT_READABLE = "payment_id must be CARD_ID:YYYY-MM on the calendar"


@router.get(
    "/payment-flow/payments/{payment_id}/transactions",
    response_model=TransactionSummary,
    tags=["payment-flow"],
)
def get_payment_transactions(
    payment_id: str,
    access: AccessContext = Depends(build_access_context),
    card_index: SourceCardIndex = Depends(get_source_card_index),
):
    try:
        with postgres_connection() as conn:
            window = PaymentScheduleService(conn, card_index=card_index).resolve_payment_window(
                payment_id=payment_id,
                access=access,
            )
            result = list_payment_transactions(conn, window, viewer_user_id=access.user_id)
        return to_transaction_summary(result, card_index)
    except (PaymentRequestError, OutsideCalendarError):


        failure = HTTPException(status_code=400, detail=PAYMENT_ID_NOT_READABLE)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="transactions.get_payment_transactions", detail=DATABASE_NOT_CONFIGURED)
    except Exception as exc:
        failure = server_error(exc, operation="transactions.get_payment_transactions")
    raise failure from None


def get_transaction_service():
    return TransactionService()


MAX_SUMMARY_MONTHS = 36


def _parse_month_param(month: Optional[str]) -> Optional[date]:
    if month is None:
        return None
    try:
        return date.fromisoformat(f"{month}-01")
    except ValueError:
        failure = HTTPException(status_code=400, detail="month must be YYYY-MM")
    raise failure from None


def _parse_month_list_param(months: Optional[str]) -> list[date]:
    if months is None or not months.strip():
        raise HTTPException(status_code=400, detail="months is required")
    parsed: list[date] = []
    for raw in months.split(","):
        value = raw.strip()
        if not value:
            continue
        parsed.append(_parse_month_param(value))
    if not parsed:
        raise HTTPException(status_code=400, detail="months is required")
    if len(parsed) > MAX_SUMMARY_MONTHS:
        raise HTTPException(
            status_code=400,
            detail=f"months accepts at most {MAX_SUMMARY_MONTHS} entries",
        )


    earliest, latest = min(parsed), max(parsed)
    span = (latest.year - earliest.year) * 12 + latest.month - earliest.month + 1
    if span > MAX_SUMMARY_MONTHS:
        raise HTTPException(
            status_code=400,
            detail=f"months must span at most {MAX_SUMMARY_MONTHS} months",
        )
    return parsed


def _parse_scope_param(scope: Optional[str]) -> Optional[str]:
    if scope is None:
        return None
    if scope not in {"shared", "personal"}:
        raise HTTPException(status_code=400, detail="scope must be shared or personal")
    return scope


_OWNER_USER_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


def _parse_owner_param(owner: Optional[str]) -> str:


    if owner is None:
        return "me"
    if not _OWNER_USER_ID.match(owner):
        raise HTTPException(status_code=400, detail="owner must be me or a member's user id")
    return owner


@router.get("/transactions", response_model=TransactionSummary)
def get_transactions(
    scope: Optional[str] = None,
    month: Optional[str] = None,
    owner: Optional[str] = None,
    access: AccessContext = Depends(build_access_context),
    service: TransactionService = Depends(get_transaction_service),
    card_index: SourceCardIndex = Depends(get_source_card_index),
):


    if month is None:
        raise HTTPException(status_code=400, detail="month is required")
    try:
        return to_transaction_summary(
            service.get_summary(
                scope=_parse_scope_param(scope),
                month=_parse_month_param(month),
                access=access,
                owner=_parse_owner_param(owner),
            ),
            card_index,
        )
    except PartnerRowsNotVisibleError:
        failure = HTTPException(status_code=403, detail=PARTNER_ROWS_NOT_VISIBLE)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="transactions.get_transactions", detail=DATABASE_NOT_CONFIGURED)
    except HTTPException:
        raise
    except Exception as exc:
        failure = server_error(exc, operation="transactions.get_transactions")
    raise failure from None


@router.get("/dashboard/transactions", response_model=TransactionSummary)
def get_dashboard_transactions(
    month: str,
    scope: Optional[str] = None,
    owner: Optional[str] = None,
    access: AccessContext = Depends(build_access_context),
    service: TransactionService = Depends(get_transaction_service),
    card_index: SourceCardIndex = Depends(get_source_card_index),
):


    return get_transactions(
        scope=scope, month=month, owner=owner, access=access, service=service, card_index=card_index
    )


@router.get("/dashboard/summary", response_model=DashboardSummaryItem)
def get_dashboard_summary(
    scope: str,
    month: str,
    owner: Optional[str] = None,
    access: AccessContext = Depends(build_access_context),
    service: TransactionService = Depends(get_transaction_service),
):
    try:
        parsed_scope = _parse_scope_param(scope)
        parsed_month = _parse_month_param(month)
        if parsed_scope is None or parsed_month is None:
            raise HTTPException(status_code=400, detail="scope and month are required")
        return to_dashboard_summary_item(
            service.get_dashboard_summary(
                scope=parsed_scope,
                month=parsed_month,
                access=access,
                owner=_parse_owner_param(owner),
            )
        )
    except PartnerRowsNotVisibleError:
        failure = HTTPException(status_code=403, detail=PARTNER_ROWS_NOT_VISIBLE)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="transactions.get_dashboard_summary", detail=DATABASE_NOT_CONFIGURED)
    except HTTPException:
        raise
    except Exception as exc:
        failure = server_error(exc, operation="transactions.get_dashboard_summary")
    raise failure from None


@router.get("/dashboard/monthly-summaries", response_model=List[DashboardMonthlySummaryItem])
def get_dashboard_monthly_summaries(
    months: str,
    owner: Optional[str] = None,
    access: AccessContext = Depends(build_access_context),
    service: TransactionService = Depends(get_transaction_service),
):
    try:
        return [
            to_dashboard_monthly_summary_item(item)
            for item in service.get_dashboard_summaries(
                months=_parse_month_list_param(months),
                access=access,
                owner=_parse_owner_param(owner),
            )
        ]
    except PartnerRowsNotVisibleError:
        failure = HTTPException(status_code=403, detail=PARTNER_ROWS_NOT_VISIBLE)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="transactions.get_dashboard_monthly_summaries", detail=DATABASE_NOT_CONFIGURED)
    except HTTPException:
        raise
    except Exception as exc:
        failure = server_error(exc, operation="transactions.get_dashboard_monthly_summaries")
    raise failure from None


@router.get(
    "/dashboard/category-monthly-summaries",
    response_model=List[CategoryMonthlyTotalItem],
)
def get_dashboard_category_monthly_summaries(
    months: str,
    owner: Optional[str] = None,
    access: AccessContext = Depends(build_group_access_context),
    service: TransactionService = Depends(get_transaction_service),
):


    try:
        return [
            to_category_monthly_total_item(item)
            for item in service.get_category_monthly_totals(
                months=_parse_month_list_param(months),
                access=access,
                owner=_parse_owner_param(owner),
            )
        ]
    except PartnerRowsNotVisibleError:
        failure = HTTPException(status_code=403, detail=PARTNER_ROWS_NOT_VISIBLE)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="transactions.get_dashboard_category_monthly_summaries", detail=DATABASE_NOT_CONFIGURED)
    except HTTPException:
        raise
    except Exception as exc:
        failure = server_error(exc, operation="transactions.get_dashboard_category_monthly_summaries")
    raise failure from None


@router.put("/transactions/{transaction_id}", response_model=TransactionItem)
def update_transaction(
    transaction_id: int,
    payload: TransactionUpsertRequest,
    access: AccessContext = Depends(build_access_context),
    service: TransactionService = Depends(get_transaction_service),
    expected_revision: Annotated[Optional[int], Header(alias="X-Expected-Revision")] = None,
    card_index: SourceCardIndex = Depends(get_source_card_index),
):
    try:
        return to_transaction_item(
            service.update_transaction(
                transaction_id,
                to_transaction_draft(payload),
                access,
                expected_revision=expected_revision,
                card_index=card_index,
            ),
            card_index,
        )
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="transactions.update_transaction", detail=DATABASE_NOT_CONFIGURED)
    except TransactionNotFoundError:
        failure = HTTPException(status_code=404, detail=TRANSACTION_NOT_FOUND)
    except (LedgerBusyError, Refusal):


        raise
    except Exception as exc:
        failure = server_error(exc, operation="transactions.update_transaction")
    raise failure from None


@router.put("/transactions/{transaction_id}/override", response_model=OverrideSaveResponse)
def update_transaction_override_only(
    transaction_id: int,
    payload: TransactionUpsertRequest,
    access: AccessContext = Depends(build_access_context),
    service: TransactionService = Depends(get_transaction_service),
    expected_revision: Annotated[Optional[int], Header(alias="X-Expected-Revision")] = None,
    card_index: SourceCardIndex = Depends(get_source_card_index),
):
    try:
        resolved_transaction_id = service.update_override_by_row_id(
            transaction_id,
            to_transaction_draft(payload),
            access,
            expected_revision=expected_revision,
            card_index=card_index,
        )
        return OverrideSaveResponse(transaction_id=resolved_transaction_id, saved=True)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="transactions.update_transaction_override_only", detail=DATABASE_NOT_CONFIGURED)
    except TransactionNotFoundError:
        failure = HTTPException(status_code=404, detail=TRANSACTION_NOT_FOUND)
    except (LedgerBusyError, Refusal):


        raise
    except Exception as exc:
        failure = server_error(exc, operation="transactions.update_transaction_override_only")
    raise failure from None


@router.put("/transactions/by-transaction-id/{transaction_id}/override", response_model=OverrideSaveResponse)
def update_transaction_override_by_transaction_id(
    transaction_id: str,
    payload: TransactionOverrideRequest,
    access: AccessContext = Depends(build_access_context),
    service: TransactionService = Depends(get_transaction_service),
    expected_revision: Annotated[Optional[int], Header(alias="X-Expected-Revision")] = None,
    card_index: SourceCardIndex = Depends(get_source_card_index),
):
    try:
        resolved_transaction_id = service.update_override_by_transaction_id(
            transaction_id,
            to_transaction_draft(payload),
            access,
            expected_revision=expected_revision,
            card_index=card_index,

            remember_for_merchant=payload.remember_for_merchant,
        )
        return OverrideSaveResponse(transaction_id=resolved_transaction_id, saved=True)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="transactions.update_transaction_override_by_transaction_id", detail=DATABASE_NOT_CONFIGURED)
    except TransactionNotFoundError:
        failure = HTTPException(status_code=404, detail=TRANSACTION_NOT_FOUND)
    except (LedgerBusyError, Refusal):


        raise
    except Exception as exc:
        failure = server_error(exc, operation="transactions.update_transaction_override_by_transaction_id")
    raise failure from None


@router.put("/transactions/by-transaction-id/{transaction_id}/settlement", response_model=OverrideSaveResponse)
def update_transaction_settlement_by_transaction_id(
    transaction_id: str,
    payload: SettlementOverrideRequest,
    access: AccessContext = Depends(build_access_context),
    service: TransactionService = Depends(get_transaction_service),
    card_index: SourceCardIndex = Depends(get_source_card_index),
):
    try:
        resolved = service.update_settlement_override_by_transaction_id(
            transaction_id, payload.override, access, card_index=card_index,
        )
        return OverrideSaveResponse(transaction_id=resolved, saved=True)
    except TransactionUnsupportedError as exc:
        failure = server_error(exc, operation="transactions.update_transaction_settlement_by_transaction_id", status_code=501, detail=NOT_SUPPORTED)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="transactions.update_transaction_settlement_by_transaction_id", detail=DATABASE_NOT_CONFIGURED)
    except TransactionNotFoundError:
        failure = HTTPException(status_code=404, detail=TRANSACTION_NOT_FOUND)
    except (LedgerBusyError, Refusal):


        raise
    except Exception as exc:
        failure = server_error(exc, operation="transactions.update_transaction_settlement_by_transaction_id")
    raise failure from None


@router.post("/transactions/refile", response_model=RefileResponse)
def refile_transactions(
    payload: RefileRequest,
    access: AccessContext = Depends(build_access_context),
    service: TransactionService = Depends(get_transaction_service),
    card_index: SourceCardIndex = Depends(get_source_card_index),
):
    try:
        results = service.refile(
            [
                (item.transaction_id, item.from_.scope, item.from_.owner_user_id, item.to.scope, item.to.owner_user_id)
                for item in payload.items
            ],
            access,
            card_index=card_index,
        )
        return RefileResponse(items=[RefileResultItem(**result) for result in results])
    except PartnerRowsNotVisibleError:
        failure = HTTPException(status_code=403, detail=PARTNER_ROWS_NOT_VISIBLE)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="transactions.refile_transactions", detail=DATABASE_NOT_CONFIGURED)
    except TransactionNotFoundError:
        failure = HTTPException(status_code=404, detail=TRANSACTION_NOT_FOUND)
    except (LedgerBusyError, Refusal):


        raise
    except Exception as exc:
        failure = server_error(exc, operation="transactions.refile_transactions")
    raise failure from None


@router.post("/transactions/overrides/bulk", response_model=OverrideBulkSaveResponse)
def update_transaction_overrides_bulk(
    payload: TransactionOverrideBulkRequest,
    access: AccessContext = Depends(build_access_context),
    service: TransactionService = Depends(get_transaction_service),
    card_index: SourceCardIndex = Depends(get_source_card_index),
):
    try:
        saved_ids = service.update_overrides_by_transaction_id(
            [(item.transaction_id, to_transaction_draft(item)) for item in payload.items],
            access,
            card_index=card_index,
        )
        return OverrideBulkSaveResponse(
            items=[OverrideSaveResponse(transaction_id=transaction_id, saved=True) for transaction_id in saved_ids]
        )
    except TransactionUnsupportedError as exc:
        failure = server_error(exc, operation="transactions.update_transaction_overrides_bulk", status_code=501, detail=NOT_SUPPORTED)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="transactions.update_transaction_overrides_bulk", detail=DATABASE_NOT_CONFIGURED)
    except TransactionNotFoundError:
        failure = HTTPException(status_code=404, detail=TRANSACTION_NOT_FOUND)
    except (LedgerBusyError, Refusal):


        raise
    except Exception as exc:
        failure = server_error(exc, operation="transactions.update_transaction_overrides_bulk")
    raise failure from None

