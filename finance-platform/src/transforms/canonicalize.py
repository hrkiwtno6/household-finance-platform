from __future__ import annotations

import hashlib
from decimal import Decimal

from classification.override_handler import apply_overrides
from classification.category_feedback_store import CategoryFeedbackKnowledge
from classification.transaction_classifier import classify_transaction
from core.models import CanonicalTransaction, StagingTransaction
from transforms.enrich_account import account_from_source_definition
from transforms.normalize_amount import normalize_amount
from transforms.normalize_date import normalize_date
from transforms.normalize_merchant import normalize_merchant


LEDGER_AMOUNT_LIMIT = 2_147_483_647


def transaction_id_for(source: str, account_id: str, source_record_id: str, owner_user_id: str | None = None) -> str:
    seed = f"{source}|{account_id}|{source_record_id}"
    if owner_user_id:
        seed = f"{owner_user_id}|{seed}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]


def legacy_transaction_id_for(source: str, account_id: str, occurred_at, merchant: str, amount) -> str:
    seed = f"{source}|{account_id}|{occurred_at.date().isoformat()}|{merchant}|{amount}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]


def canonicalize(
    staging: StagingTransaction,
    source_definition: dict,
    merchant_aliases: dict,
    category_rules: dict,
    embedding_config: dict | None = None,
    overrides: dict[str, dict] | None = None,
    embedder=None,
    feedback_knowledge: CategoryFeedbackKnowledge | None = None,
) -> CanonicalTransaction:
    account = account_from_source_definition(source_definition)
    occurred_at = normalize_date(staging.occurred_at_raw)
    amount_multiplier = Decimal(str(source_definition.get("amount_multiplier", "1")))
    amount = normalize_amount(staging.amount_raw) * amount_multiplier
    if abs(amount) > LEDGER_AMOUNT_LIMIT:

        raise ValueError("the amount does not fit the ledger")
    merchant = normalize_merchant(staging.merchant_raw, merchant_aliases)
    transaction_id = transaction_id_for(staging.source, account["account_id"], staging.source_record_id, staging.owner_user_id)
    legacy_transaction_id = legacy_transaction_id_for(
        staging.source, account["account_id"], occurred_at, merchant, amount
    )
    override = (overrides or {}).get(transaction_id, (overrides or {}).get(legacy_transaction_id, {}))

    if "category" in override or "cashflow_group" in override:
        category = override.get("category") or "uncategorized"
        cashflow_group = override.get("cashflow_group") or category_rules.get("defaults", {}).get("expense", {}).get(
            "cashflow_group",
            "variable_expense",
        )
        category_source = "manual"
        category_score = 1.0
        needs_review = False
    else:
        decision = classify_transaction(
            merchant,
            amount,
            category_rules,
            embedding_config,
            embedder=embedder,
            feedback_knowledge=feedback_knowledge,
        )
        category, cashflow_group = decision.category, decision.cashflow_group
        category_source = decision.source
        category_score = decision.score
        needs_review = decision.needs_review

        if account["account_type"] == "credit_card" and cashflow_group == "income" and category_source != "feedback_success":
            expense_default = category_rules.get("defaults", {}).get("expense", {})
            category = expense_default.get("category", "uncategorized")
            cashflow_group = expense_default.get("cashflow_group", "variable_expense")


            needs_review = category == "uncategorized"

    record = CanonicalTransaction(
        transaction_id=transaction_id,
        source=staging.source,
        account_id=account["account_id"],
        account_name=account["account_name"],
        occurred_at=occurred_at,
        merchant_name=merchant,
        amount=amount,
        currency="JPY",
        category=category,
        cashflow_group=cashflow_group,
        source_record_id=staging.source_record_id,
        category_source=category_source,
        category_score=category_score,
        needs_review=needs_review,
        owner_user_id=staging.owner_user_id,
    )
    effective_overrides = dict(overrides or {})
    if override and transaction_id not in effective_overrides:
        effective_overrides[transaction_id] = override
    return apply_overrides(record, effective_overrides)
