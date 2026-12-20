from __future__ import annotations

from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException

from src.domain.idempotency import (
    KEY_INVALID_MESSAGE,
    KEY_REUSED_MESSAGE,
    IdempotencyKeyInvalidError,
    IdempotencyKeyReusedError,
)
from src.domain.refusals import Refusal
from src.infrastructure.household_write_lock import LedgerBusyError
from src.infrastructure.postgres import DatabaseConfigurationError
from src.modules.advance_transactions.service import ADVANCE_NOT_FOUND, AdvanceNotFoundError
from src.modules.manual_transactions.schemas import (
    ManualTransactionAuditItem,
    ManualTransactionCreateRequest,
    ManualTransactionItem,
    ManualTransactionUpdateRequest,
)
from src.modules.payment_flow.card_index import SourceCardIndex, get_source_card_index
from src.modules.manual_transactions.service import (
    MANUAL_TRANSACTION_NOT_FOUND,
    ManualTransactionNotFoundError,
    ManualTransactionService,
)
from src.presentation.server_errors import DATABASE_NOT_CONFIGURED, server_error


from src.security.dependencies import build_group_access_context
from src.security.models import AccessContext
from src.security.request_text import StorableTextRoute


router = APIRouter(route_class=StorableTextRoute, prefix="/manual-transactions", tags=["manual-transactions"])


def get_manual_transaction_service(
    card_index: SourceCardIndex = Depends(get_source_card_index),
) -> ManualTransactionService:
    return ManualTransactionService(card_index=card_index)


@router.post("", response_model=ManualTransactionItem, status_code=201)
def create_manual_transaction(
    payload: ManualTransactionCreateRequest,
    access: AccessContext = Depends(build_group_access_context),
    service: ManualTransactionService = Depends(get_manual_transaction_service),


    idempotency_key: Annotated[Optional[str], Header(alias="Idempotency-Key")] = None,
):
    try:
        return service.create_transaction(payload, access, idempotency_key=idempotency_key)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="manual_transactions.create_manual_transaction", detail=DATABASE_NOT_CONFIGURED)

    except IdempotencyKeyInvalidError:
        failure = HTTPException(status_code=422, detail={"code": "idempotency_key_invalid", "message": KEY_INVALID_MESSAGE})
    except IdempotencyKeyReusedError:
        failure = HTTPException(status_code=422, detail={"code": "idempotency_key_reused", "message": KEY_REUSED_MESSAGE})
    except AdvanceNotFoundError:


        failure = HTTPException(status_code=404, detail=ADVANCE_NOT_FOUND)
    except (LedgerBusyError, Refusal):


        raise
    except Exception as exc:
        failure = server_error(exc, operation="manual_transactions.create_manual_transaction")
    raise failure from None


@router.get("/{transaction_id}", response_model=ManualTransactionItem)
def get_manual_transaction(
    transaction_id: str,
    access: AccessContext = Depends(build_group_access_context),
    service: ManualTransactionService = Depends(get_manual_transaction_service),
):
    try:
        return service.get_transaction(transaction_id, access)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="manual_transactions.get_manual_transaction", detail=DATABASE_NOT_CONFIGURED)
    except ManualTransactionNotFoundError:
        failure = HTTPException(status_code=404, detail=MANUAL_TRANSACTION_NOT_FOUND)
    except Exception as exc:
        failure = server_error(exc, operation="manual_transactions.get_manual_transaction")
    raise failure from None


@router.get("/{transaction_id}/history", response_model=List[ManualTransactionAuditItem])
def get_manual_transaction_history(
    transaction_id: str,
    access: AccessContext = Depends(build_group_access_context),
    service: ManualTransactionService = Depends(get_manual_transaction_service),
):
    try:
        return service.get_transaction_history(transaction_id, access)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="manual_transactions.get_manual_transaction_history", detail=DATABASE_NOT_CONFIGURED)
    except ManualTransactionNotFoundError:
        failure = HTTPException(status_code=404, detail=MANUAL_TRANSACTION_NOT_FOUND)
    except Exception as exc:
        failure = server_error(exc, operation="manual_transactions.get_manual_transaction_history")
    raise failure from None


@router.patch("/{transaction_id}", response_model=ManualTransactionItem)
def update_manual_transaction(
    transaction_id: str,
    payload: ManualTransactionUpdateRequest,
    access: AccessContext = Depends(build_group_access_context),
    service: ManualTransactionService = Depends(get_manual_transaction_service),
):
    try:
        return service.update_transaction(transaction_id, payload, access)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="manual_transactions.update_manual_transaction", detail=DATABASE_NOT_CONFIGURED)
    except ManualTransactionNotFoundError:
        failure = HTTPException(status_code=404, detail=MANUAL_TRANSACTION_NOT_FOUND)
    except (LedgerBusyError, Refusal):


        raise
    except Exception as exc:
        failure = server_error(exc, operation="manual_transactions.update_manual_transaction")
    raise failure from None


@router.delete("/{transaction_id}", response_model=ManualTransactionItem)
def delete_manual_transaction(
    transaction_id: str,
    access: AccessContext = Depends(build_group_access_context),
    service: ManualTransactionService = Depends(get_manual_transaction_service),
):
    try:
        return service.delete_transaction(transaction_id, access)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="manual_transactions.delete_manual_transaction", detail=DATABASE_NOT_CONFIGURED)
    except ManualTransactionNotFoundError:
        failure = HTTPException(status_code=404, detail=MANUAL_TRANSACTION_NOT_FOUND)
    except (LedgerBusyError, Refusal):


        raise
    except Exception as exc:
        failure = server_error(exc, operation="manual_transactions.delete_manual_transaction")
    raise failure from None
