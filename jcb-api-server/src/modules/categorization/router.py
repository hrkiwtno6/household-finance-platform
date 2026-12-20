from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from src.domain.refusals import Refusal
from src.infrastructure.household_write_lock import LedgerBusyError
from src.infrastructure.postgres import DatabaseConfigurationError
from src.modules.categorization.schemas import (
    CategoryFeedbackRequest,
    MerchantCategoryFeedbackBulkRequest,
    MerchantCategoryFeedbackBulkResponse,
)
from src.modules.categorization.service import CategorizationService
from src.modules.payment_flow.card_index import SourceCardIndex, get_source_card_index
from src.modules.transactions.mappers import to_transaction_item
from src.modules.transactions.schemas import TransactionItem
from src.modules.transactions.service import TransactionNotFoundError
from src.presentation.server_errors import DATABASE_NOT_CONFIGURED, server_error
from src.security.authorization_additional import TRANSACTION_NOT_FOUND
from src.security.dependencies import build_access_context
from src.security.models import AccessContext
from src.security.request_text import StorableTextRoute

router = APIRouter(route_class=StorableTextRoute, tags=["categorization"])


def get_categorization_service():
    return CategorizationService()


@router.post("/transactions/{transaction_id}/category-feedback", response_model=TransactionItem)
def record_category_feedback(
    transaction_id: int,
    payload: CategoryFeedbackRequest,
    access: AccessContext = Depends(build_access_context),
    service: CategorizationService = Depends(get_categorization_service),
    card_index: SourceCardIndex = Depends(get_source_card_index),
):
    try:
        return to_transaction_item(service.record_category_feedback(transaction_id, payload.status, access), card_index)
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="categorization.record_category_feedback", detail=DATABASE_NOT_CONFIGURED)
    except TransactionNotFoundError:
        failure = HTTPException(status_code=404, detail=TRANSACTION_NOT_FOUND)
    except (LedgerBusyError, Refusal):


        raise
    except Exception as exc:
        failure = server_error(exc, operation="categorization.record_category_feedback")
    raise failure from None


@router.post("/categorization-feedback/bulk", response_model=MerchantCategoryFeedbackBulkResponse)
def record_category_feedback_bulk(
    payload: MerchantCategoryFeedbackBulkRequest,
    access: AccessContext = Depends(build_access_context),
    service: CategorizationService = Depends(get_categorization_service),
    card_index: SourceCardIndex = Depends(get_source_card_index),
):
    try:
        return MerchantCategoryFeedbackBulkResponse(
            items=[
                to_transaction_item(transaction, card_index)
                for transaction in service.record_category_feedback_bulk(
                    [item.model_dump() for item in payload.items],
                    access,
                )
            ]
        )
    except DatabaseConfigurationError as exc:
        failure = server_error(exc, operation="categorization.record_category_feedback_bulk", detail=DATABASE_NOT_CONFIGURED)
    except (LedgerBusyError, Refusal):


        raise
    except Exception as exc:
        failure = server_error(exc, operation="categorization.record_category_feedback_bulk")
    raise failure from None
