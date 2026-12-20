from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from src.domain.calendar_months import OutsideCalendarError
from src.infrastructure.postgres import DatabaseConfigurationError, postgres_connection
from src.modules.payment_flow.card_index import SourceCardIndex, get_source_card_index
from src.modules.payment_flow.schedule_schemas import PaymentScheduleResponse
from src.modules.payment_flow.schedule_service import PaymentRequestError, PaymentScheduleService
from src.presentation.server_errors import DATABASE_NOT_CONFIGURED, server_error
from src.security.dependencies import build_access_context
from src.security.models import AccessContext
from src.security.request_text import StorableTextRoute


router = APIRouter(route_class=StorableTextRoute, prefix="/dashboard", tags=["payment-schedule"])


SCHEDULE_RANGE_NOT_READABLE = (
    "from and to must be months on the calendar, from not after to, at most 3 months apart"
)
FROM_NOT_A_MONTH = "from must be YYYY-MM"
TO_NOT_A_MONTH = "to must be YYYY-MM"


def _parse_month(value: str, *, field: str) -> date:
    try:
        return date.fromisoformat(f"{value}-01")
    except ValueError:

        if field == "from":
            failure = HTTPException(status_code=400, detail=FROM_NOT_A_MONTH)
        else:
            failure = HTTPException(status_code=400, detail=TO_NOT_A_MONTH)
    raise failure from None


@router.get("/payment-schedule", response_model=PaymentScheduleResponse)
def get_payment_schedule(
    from_: Annotated[str, Query(alias="from")],
    to: Annotated[str, Query()],
    access: AccessContext = Depends(build_access_context),
    card_index: SourceCardIndex = Depends(get_source_card_index),
):

    from_month = _parse_month(from_, field="from")
    to_month = _parse_month(to, field="to")
    try:
        with postgres_connection() as conn:
            return PaymentScheduleService(conn, card_index=card_index).get_schedule(
                from_month=from_month,
                to_month=to_month,
                access=access,
            )
    except (PaymentRequestError, OutsideCalendarError):


        failure = HTTPException(status_code=400, detail=SCHEDULE_RANGE_NOT_READABLE)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="payment_flow.get_payment_schedule", detail=DATABASE_NOT_CONFIGURED)
    except Exception as exc:
        failure = server_error(exc, operation="payment_flow.get_payment_schedule")
    raise failure from None


@router.get("/payment-history", response_model=PaymentScheduleResponse)
def get_payment_history(
    access: AccessContext = Depends(build_access_context),
    card_index: SourceCardIndex = Depends(get_source_card_index),
):


    try:
        with postgres_connection() as conn:
            return PaymentScheduleService(conn, card_index=card_index).get_history(access=access)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="payment_flow.get_payment_history", detail=DATABASE_NOT_CONFIGURED)
    except Exception as exc:


        failure = server_error(exc, operation="payment_flow.get_payment_history")
    raise failure from None
