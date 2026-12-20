from __future__ import annotations

from fastapi import Depends, HTTPException

from src.modules.transactions.models import Transaction
from src.modules.transactions.repository import TransactionRepository
from src.security.access_context import build_repository_scope
from src.security.authorization_base import require_active_user
from src.security.models import AccessContext, AuthenticatedUser


def require_group_membership(user: AuthenticatedUser = Depends(require_active_user)) -> AuthenticatedUser:
    if not user.group_id:
        raise HTTPException(status_code=403, detail="Group membership is required")
    return user


TRANSACTION_NOT_FOUND = "Transaction not found"


class TransactionNotVisibleError(LookupError):


    def __init__(self) -> None:
        super().__init__(TRANSACTION_NOT_FOUND)


def require_transaction_access(
    repository: TransactionRepository,
    access: AccessContext,
    *,
    row_id: int | None = None,
    transaction_id: str | None = None,
) -> Transaction:
    scope = build_repository_scope(access)
    if row_id is not None:
        row = repository.get(row_id, **scope.as_kwargs())
    elif transaction_id is not None:
        row = repository.get_by_transaction_id(transaction_id, **scope.as_kwargs())
    else:
        raise ValueError("row_id or transaction_id is required")
    if row is None:
        raise TransactionNotVisibleError()
    return row
