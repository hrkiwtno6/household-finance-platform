from __future__ import annotations

import logging
from typing import List

from fastapi import APIRouter, Depends, HTTPException

from src.domain.refusals import Refusal
from src.infrastructure.household_write_lock import LedgerBusyError
from src.infrastructure.postgres import DatabaseConfigurationError
from src.modules.categories.schemas import (
    CategoryCatalogItem,
    CreateCategoryRequest,
    DeleteCategoryResponse,
    UpdateCategoryRequest,
)
from src.modules.categories.service import (
    CategoryGroupMissingError,
    CategoryKeyRequiredError,
    CategoryNotFoundError,
    CategoryService,
)
from src.presentation.server_errors import server_error
from src.security.dependencies import build_group_access_context
from src.security.models import AccessContext
from src.security.request_text import StorableTextRoute

logger = logging.getLogger(__name__)


router = APIRouter(route_class=StorableTextRoute, tags=["categories"])


DATABASE_ERROR = "Category catalog is unavailable"


def get_category_service():
    return CategoryService()


@router.get("/categories", response_model=List[CategoryCatalogItem])
def get_categories(
    access: AccessContext = Depends(build_group_access_context),
    service: CategoryService = Depends(get_category_service),
):
    try:
        items = service.list_categories(access)
    except CategoryGroupMissingError:
        failure = HTTPException(status_code=403, detail="User has no group")
    except DatabaseConfigurationError:
        logger.exception("category catalog is not configured")
        failure = HTTPException(status_code=500, detail=DATABASE_ERROR)
    else:
        return [CategoryCatalogItem(**item) for item in items]
    raise failure from None


@router.post("/categories", response_model=CategoryCatalogItem, status_code=201)
def create_category(
    payload: CreateCategoryRequest,
    access: AccessContext = Depends(build_group_access_context),
    service: CategoryService = Depends(get_category_service),
):
    try:
        created = service.create_category(payload.model_dump(), access)
    except CategoryGroupMissingError:
        failure = HTTPException(status_code=403, detail="User has no group")
    except CategoryKeyRequiredError:
        failure = HTTPException(status_code=400, detail="Category key is required")
    except (LedgerBusyError, Refusal):

        raise
    except DatabaseConfigurationError:
        logger.exception("category catalog is not configured")
        failure = HTTPException(status_code=500, detail=DATABASE_ERROR)
    except Exception as exc:


        failure = server_error(exc, operation="categories.create_category")
    else:
        return CategoryCatalogItem(**created)
    raise failure from None


@router.patch("/categories/{category_key}", response_model=CategoryCatalogItem)
def update_category(
    category_key: str,
    payload: UpdateCategoryRequest,
    access: AccessContext = Depends(build_group_access_context),
    service: CategoryService = Depends(get_category_service),
):
    try:
        updated = service.update_category(category_key, payload.model_dump(), access)
    except CategoryNotFoundError:


        failure = HTTPException(status_code=404, detail="Category not found")
    except CategoryGroupMissingError:
        failure = HTTPException(status_code=403, detail="User has no group")
    except DatabaseConfigurationError:
        logger.exception("category catalog is not configured")
        failure = HTTPException(status_code=500, detail=DATABASE_ERROR)
    else:
        return CategoryCatalogItem(**updated)
    raise failure from None


@router.delete("/categories/{category_key}", response_model=DeleteCategoryResponse)
def delete_category(
    category_key: str,
    access: AccessContext = Depends(build_group_access_context),
    service: CategoryService = Depends(get_category_service),
):
    try:
        service.delete_category(category_key, access)
    except CategoryNotFoundError:
        failure = HTTPException(status_code=404, detail="Category not found")
    except CategoryGroupMissingError:
        failure = HTTPException(status_code=403, detail="User has no group")
    except DatabaseConfigurationError:
        logger.exception("category catalog is not configured")
        failure = HTTPException(status_code=500, detail=DATABASE_ERROR)
    else:
        return DeleteCategoryResponse(key=category_key, deleted=True)
    raise failure from None
