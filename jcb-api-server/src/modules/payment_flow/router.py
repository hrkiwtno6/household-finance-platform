from typing import List

from fastapi import APIRouter, Depends, HTTPException

from src.infrastructure.household_write_lock import LedgerBusyError
from src.modules.payment_flow.card_index import SourceCardIndex, get_source_card_index
from src.modules.payment_flow.repository import PAYMENT_NOT_FOUND, PaymentNotFoundError
from src.modules.payment_flow.schemas import (
    PaymentCardOption,
    PaymentStatusItem,
    PaymentStatusUpdateRequest,
)
from src.modules.payment_flow.service import PaymentFlowService, card_options
from src.presentation.server_errors import server_error
from src.security.dependencies import build_group_access_context
from src.security.models import AccessContext
from src.security.request_text import StorableTextRoute


router = APIRouter(route_class=StorableTextRoute, prefix="/payment-flow", tags=["payment-flow"])


def get_payment_flow_service(
    card_index: SourceCardIndex = Depends(get_source_card_index),
) -> PaymentFlowService:


    return PaymentFlowService(card_index=card_index)


@router.get("/cards", response_model=List[PaymentCardOption])
def get_payment_cards(
    access: AccessContext = Depends(build_group_access_context),
    card_index: SourceCardIndex = Depends(get_source_card_index),
    service: PaymentFlowService = Depends(get_payment_flow_service),
):


    try:
        return card_options(card_index, service.held_card_ids(access.group_id))
    except Exception as e:
        failure = server_error(e, operation="payment_flow.get_payment_cards")
    raise failure from None


@router.get("/statuses", response_model=List[PaymentStatusItem])
def get_payment_statuses(
    access: AccessContext = Depends(build_group_access_context),
    service: PaymentFlowService = Depends(get_payment_flow_service),
):
    try:
        return service.get_statuses(access.group_id)
    except Exception as e:
        failure = server_error(e, operation="payment_flow.get_payment_statuses")
    raise failure from None


@router.put("/statuses/{payment_id}", response_model=PaymentStatusItem)
def put_payment_status(
    payment_id: str,
    payload: PaymentStatusUpdateRequest,
    access: AccessContext = Depends(build_group_access_context),
    service: PaymentFlowService = Depends(get_payment_flow_service),
):
    try:
        return service.put_status(payment_id, payload.status, access)
    except LedgerBusyError:


        raise
    except PaymentNotFoundError:


        failure = HTTPException(status_code=404, detail=PAYMENT_NOT_FOUND)
    except Exception as e:
        failure = server_error(e, operation="payment_flow.put_payment_status")
    raise failure from None
