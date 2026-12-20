from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from src.domain.refusals import Refusal
from src.infrastructure.household_write_lock import LedgerBusyError
from src.infrastructure.postgres import DatabaseConfigurationError
from src.modules.advance_transactions.schemas import (
    AdvanceConvertRequest,
    AdvanceGroupItem,
)
from src.modules.advance_transactions.service import (
    ADVANCE_NOT_FOUND,
    AdvanceNotFoundError,
    AdvanceSourceNotFoundError,
    AdvanceTransactionService,
)
from src.modules.payment_flow.card_index import SourceCardIndex, get_source_card_index
from src.presentation.server_errors import DATABASE_NOT_CONFIGURED, server_error
from src.security.authorization_additional import TRANSACTION_NOT_FOUND


from src.security.dependencies import build_group_access_context
from src.security.models import AccessContext
from src.security.request_text import StorableTextRoute


router = APIRouter(route_class=StorableTextRoute, prefix="/advance-transactions", tags=["advance-transactions"])


def get_advance_transaction_service(
    card_index: SourceCardIndex = Depends(get_source_card_index),
) -> AdvanceTransactionService:
    return AdvanceTransactionService(card_index=card_index)


def _answer(call):
    try:
        return call()
    except (LedgerBusyError, Refusal):


        raise
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="advance_transactions._answer", detail=DATABASE_NOT_CONFIGURED)
    except AdvanceSourceNotFoundError:

        failure = HTTPException(status_code=404, detail=TRANSACTION_NOT_FOUND)
    except AdvanceNotFoundError:
        failure = HTTPException(status_code=404, detail=ADVANCE_NOT_FOUND)
    except Exception as exc:


        failure = server_error(exc, operation="advance_transactions._answer")
    raise failure from None


@router.post("/from/{transaction_id}", response_model=AdvanceGroupItem, status_code=201)
def convert_to_advance(
    transaction_id: str,
    payload: AdvanceConvertRequest,
    access: AccessContext = Depends(build_group_access_context),
    service: AdvanceTransactionService = Depends(get_advance_transaction_service),
):
    return _answer(lambda: service.convert(transaction_id, payload, access))


@router.post("/{advance_group_id}/revert", response_model=AdvanceGroupItem)
def revert_advance(
    advance_group_id: str,
    access: AccessContext = Depends(build_group_access_context),
    service: AdvanceTransactionService = Depends(get_advance_transaction_service),
):
    return _answer(lambda: service.revert(advance_group_id, access))


@router.delete("/{advance_group_id}", response_model=AdvanceGroupItem)
def cancel_advance(
    advance_group_id: str,
    access: AccessContext = Depends(build_group_access_context),
    service: AdvanceTransactionService = Depends(get_advance_transaction_service),
):
    return _answer(lambda: service.cancel(advance_group_id, access))
