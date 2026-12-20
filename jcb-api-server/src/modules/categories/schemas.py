from __future__ import annotations

from typing import Optional

from pydantic import BaseModel


class CategoryCatalogItem(BaseModel):
    key: str
    label: str
    emoji: str = ""
    cashflow_group: str = "variable_expense"
    active: bool = True


class CreateCategoryRequest(BaseModel):
    key: str
    label: Optional[str] = None
    emoji: Optional[str] = ""
    cashflow_group: Optional[str] = "variable_expense"
    active: Optional[bool] = True


class UpdateCategoryRequest(BaseModel):
    label: Optional[str] = None
    emoji: Optional[str] = None
    cashflow_group: Optional[str] = None
    active: Optional[bool] = None


class DeleteCategoryResponse(BaseModel):
    key: str
    deleted: bool
