from __future__ import annotations

import hashlib
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
import re

from classification.override_handler import apply_overrides
from classification.category_feedback_store import build_category_feedback_knowledge_from_rows
from classification.embedding_classifier import EmbeddingClassifier
from classification.transaction_classifier import CategoryDecision, classify_transactions
from core.config import load_mapping, load_source_definition, load_structured_file
from core.models import CanonicalTransaction
from transforms.normalize_merchant import normalize_merchant
from transforms.source_priority import reconcile_canonical_records

JCB_DASHBOARD_SOURCES = {"mail_jcb_notice_v1"}
MAIL_NOTICE_SOURCES = JCB_DASHBOARD_SOURCES | {"mail_nl_notice_v1"}
JCB_SCOPE_SOURCES = {"mail_jcb_notice_v1", "jcb_meisai_csv_v1"}
NL_SCOPE_SOURCES = {"nl_csv_v1", "mail_nl_notice_v1"}
DASHBOARD_SCOPE_SOURCES = JCB_SCOPE_SOURCES | NL_SCOPE_SOURCES | {"manual_dashboard_v1"}

HOUSEHOLD_SCOPE_SOURCES = {"mail_smbc_debit_v1"}


def build_transaction_projection(
    root: Path,
    embedder=None,
    merchant_normalized_filter: set[str] | None = None,
    source_filter: set[str] | None = None,
    source_record_id_filter: set[str] | None = None,
    transaction_id_filter: set[str] | None = None,
    *,
    canonical_records: list[CanonicalTransaction | dict],
    feedback_rows: list[dict],
    overrides: dict[str, dict],
    manual_records: list[dict],
    category_rules: dict | None = None,
    embedding_config: dict | None = None,
) -> list[dict]:


    merchant_aliases = load_mapping("merchant_aliases", root)


    if category_rules is None:
        category_rules = load_mapping("category_rules", root)
    if embedding_config is None:
        embedding_config = load_mapping("category_embeddings", root)
    reconciliation_configs = _load_reconciliation_configs(root)
    feedback_knowledge = build_category_feedback_knowledge_from_rows(feedback_rows)
    legacy_mail_record_ids = _legacy_mail_record_ids(root)
    embedding_classifier = (
        EmbeddingClassifier(
            embedding_config,
            embedder=embedder,
            positive_examples_by_category=feedback_knowledge.positive_examples_by_category,
        )
        if embedding_config
        else None
    )
    account_type_by_source = _folded(account_types_by_source(root))
    default_scope_by_source = default_scopes_by_source(root)

    records: list[CanonicalTransaction] = []
    for source_record in canonical_records:
        record = source_record if isinstance(source_record, CanonicalTransaction) else CanonicalTransaction.from_dict({
            **source_record,
            "category": source_record.get("category") or "uncategorized",
            "cashflow_group": source_record.get("cashflow_group") or "variable_expense",
        })
        if source_filter and record.source not in source_filter:
            continue
        if source_record_id_filter and not _matches_source_record_filter(
            record.source, record.source_record_id, source_record_id_filter,
            message_derived_sources(root),
        ):
            continue
        if transaction_id_filter and record.transaction_id not in transaction_id_filter:
            continue
        normalized_for_filter = normalize_merchant(record.merchant_name, merchant_aliases)
        if merchant_normalized_filter and normalized_for_filter not in merchant_normalized_filter:
            continue
        records.append(record)

    records, notice_links = reconcile_canonical_records(records, reconciliation_configs)

    for row in manual_records:
        if transaction_id_filter and row.get("transaction_id") not in transaction_id_filter:
            continue
        normalized_for_filter = normalize_merchant(row["merchant_name"], merchant_aliases)
        if merchant_normalized_filter and normalized_for_filter not in merchant_normalized_filter:
            continue
        manual_source = row.get("source", "manual_dashboard_v1")
        account_type_by_source[str(manual_source).casefold()] = "credit_card"
        manual_record = CanonicalTransaction(
            transaction_id=row["transaction_id"],
            source=manual_source,
            account_id=row.get("account_id", row.get("card_id", "jcb")),
            account_name=row.get("account_name", "JCB Card"),
            occurred_at=datetime_from_iso(row["occurred_at"]),
            merchant_name=row["merchant_name"],
            amount=decimal_from_value(row["amount"]),
            currency=row.get("currency", "JPY"),
            category=row.get("category") or "uncategorized",
            cashflow_group="variable_expense",
            source_record_id=row["source_record_id"],
            scope=row.get("scope"),
        )
        records.append(manual_record)

    decisions_by_transaction_id = _classify_records(
        records,
        overrides,
        merchant_aliases,
        category_rules,
        embedding_config,
        feedback_knowledge,
        embedder=embedder,
        embedding_classifier=embedding_classifier,
    )
    projected_rows = [
        _project_record(
            record,
            overrides,
            merchant_aliases,
            category_rules,
            feedback_knowledge,
            root,
            legacy_mail_record_ids,
            account_type_by_source,
            decisions_by_transaction_id.get(record.transaction_id),
            default_scope_by_source,
        )
        for record in records
    ]
    for record, row in zip(records, projected_rows):


        link = notice_links.get(record.transaction_id)
        row["notice_transaction_id"] = link.notice_transaction_id if link else None
        row["pairing_notice_ids"] = list(link.pairing_notice_ids) if link else []
        row["pairing_row_ids"] = list(link.pairing_row_ids) if link else []

    projected_rows.sort(key=lambda row: (row["occurred_at"], row["transaction_id"]), reverse=True)
    return projected_rows


def build_jcb_dashboard_projection(
    root: Path,
    embedder=None,
    merchant_normalized_filter: set[str] | None = None,
    source_record_id_filter: set[str] | None = None,
    transaction_id_filter: set[str] | None = None,
    *,
    canonical_records: list[CanonicalTransaction | dict],
    feedback_rows: list[dict],
    overrides: dict[str, dict],
    manual_records: list[dict],
) -> list[dict]:
    return build_transaction_projection(
        root,
        embedder=embedder,
        merchant_normalized_filter=merchant_normalized_filter,


        source_filter=None,
        source_record_id_filter=source_record_id_filter,
        transaction_id_filter=transaction_id_filter,
        canonical_records=canonical_records,
        feedback_rows=feedback_rows,
        overrides=overrides,
        manual_records=manual_records,
    )


def _classify_records(
    records: list[CanonicalTransaction],
    overrides: dict[str, dict],
    merchant_aliases: dict,
    category_rules: dict,
    embedding_config: dict,
    feedback_knowledge,
    embedder=None,
    embedding_classifier: EmbeddingClassifier | None = None,
) -> dict[str, CategoryDecision]:
    classification_inputs: list[tuple[str, Decimal]] = []
    transaction_ids: list[str] = []
    for record in records:
        override = overrides.get(record.transaction_id, {})
        if "category" in override or "cashflow_group" in override:
            continue
        edited_record = apply_overrides(record, overrides)
        classification_inputs.append(
            (
                normalize_merchant(edited_record.merchant_name, merchant_aliases),
                edited_record.amount,
            )
        )
        transaction_ids.append(record.transaction_id)

    decisions = classify_transactions(
        classification_inputs,
        category_rules,
        embedding_config,
        embedder=embedder,
        embedding_classifier=embedding_classifier,
        feedback_knowledge=feedback_knowledge,
    )
    return dict(zip(transaction_ids, decisions))


def _project_record(
    record: CanonicalTransaction,
    overrides: dict[str, dict],
    merchant_aliases: dict,
    category_rules: dict,
    feedback_knowledge,
    root: Path,
    legacy_mail_record_ids: dict[str, str],
    account_type_by_source: dict[str, str | None],
    decision: CategoryDecision | None,
    default_scope_by_source: dict[str, str] | None = None,
) -> dict:
    override = overrides.get(record.transaction_id, {})
    edited_record = apply_overrides(record, overrides)
    explicit_category_override = "category" in override or "cashflow_group" in override

    normalized_merchant = normalize_merchant(edited_record.merchant_name, merchant_aliases)
    if explicit_category_override:
        category = edited_record.category
        cashflow_group = edited_record.cashflow_group
        category_source = "manual"
        category_score = 1.0
        needs_review = False
    else:
        if decision is None:
            raise ValueError(f"missing category decision for transaction_id={record.transaction_id}")


        account_type = account_type_by_source.get(str(edited_record.source).casefold())


        if account_type == "credit_card" and decision.cashflow_group == "income" and decision.source != "feedback_success":
            expense_default = category_rules.get("defaults", {}).get("expense", {})
            category = expense_default.get("category", "uncategorized")
            cashflow_group = expense_default.get("cashflow_group", "variable_expense")
            category_source = decision.source
            category_score = decision.score


            needs_review = category == "uncategorized"
        else:
            category = decision.category
            cashflow_group = decision.cashflow_group
            category_source = decision.source
            category_score = decision.score
            needs_review = decision.needs_review

    feedback = feedback_knowledge.by_merchant_category.get((normalized_merchant, category))
    if feedback is None and category_source == "feedback_failure":
        latest_feedback = feedback_knowledge.latest_by_merchant.get(normalized_merchant, {})
        feedback = latest_feedback if latest_feedback.get("status") == "failure" else None
    if feedback is None and category_source == "feedback_success":
        latest_feedback = feedback_knowledge.latest_by_merchant.get(normalized_merchant, {})
        feedback = latest_feedback if latest_feedback.get("status") == "success" else None
    feedback = feedback or {}


    scope = (
        edited_record.scope
        or _infer_scope(edited_record)
        or (default_scope_by_source or {}).get(edited_record.source)
    )

    return {
        "transaction_id": edited_record.transaction_id,
        "source": edited_record.source,
        "source_record_id": _resolve_source_record_id(
            edited_record.source,
            edited_record.source_record_id,
            legacy_mail_record_ids,
        ),
        "occurred_at": edited_record.occurred_at.isoformat(),
        "merchant_name": edited_record.merchant_name,
        "merchant_normalized": normalized_merchant,
        "amount": _amount_text(edited_record.amount),
        "category": category,
        "cashflow_group": cashflow_group,
        "category_source": category_source,
        "category_score": category_score,
        "needs_review": needs_review,
        "scope": scope,
        "category_feedback_status": feedback.get("status"),
        "category_feedback_updated_at": feedback.get("updated_at"),


        "settlement_status": edited_record.settlement_status,
        "is_edited": bool(override),
        "deleted": bool(override.get("deleted", False)),
        "deleted_at": override.get("deleted_at"),
        "deletion_reason": override.get("deletion_reason"),
    }


def _amount_text(amount: Decimal) -> str:


    return format(amount.normalize(), "f")


def _resolve_source_record_id(source: str, source_record_id: str, legacy_mail_record_ids: dict[str, str]) -> str:
    if source == "mail_jcb_notice_v1":
        return legacy_mail_record_ids.get(source_record_id, source_record_id)
    return source_record_id


def account_types_by_source(root: Path) -> dict[str, str | None]:


    definitions = Path(root) / "metadata" / "source_definitions"
    types: dict[str, str | None] = {}
    aliases: dict[str, str] = {}
    for path in sorted(definitions.glob("*.yaml")):
        definition = load_structured_file(path)
        source = definition.get("source") or path.stem
        payment = definition.get("payment")
        if payment:
            types[source] = "credit_card"
            for alias in (payment.get("source_label"), payment.get("card_id")):
                if isinstance(alias, str) and alias:
                    aliases.setdefault(alias, "credit_card")
        else:
            types[source] = (definition.get("account") or {}).get("account_type")
    for alias, account_type in aliases.items():
        types.setdefault(alias, account_type)
    return types


SCOPES = frozenset({"personal", "shared"})


def default_scopes_by_source(root: Path) -> dict[str, str]:


    definitions = Path(root) / "metadata" / "source_definitions"
    scopes: dict[str, str] = {}
    for path in sorted(definitions.glob("*.yaml")):
        definition = load_structured_file(path)
        scope = (definition.get("options") or {}).get("default_scope")
        if scope is None:
            continue
        source = definition.get("source") or path.stem
        if scope not in SCOPES:
            raise ValueError(f"{source}: options.default_scope must be one of {sorted(SCOPES)}")
        scopes[source] = scope
    return scopes


def _folded(types: dict[str, str | None]) -> dict[str, str | None]:
    folded: dict[str, str | None] = {}
    for key, value in types.items():
        folded_key = key.casefold()
        if folded.get(folded_key) != "credit_card":
            folded[folded_key] = value
    return folded


@lru_cache(maxsize=8)
def message_derived_sources(root: Path) -> frozenset[str]:


    definitions = Path(root) / "metadata" / "source_definitions"
    if not definitions.exists():
        return frozenset()
    found = set()
    for path in sorted(definitions.glob("*.yaml")):
        definition = load_structured_file(path)
        if definition.get("options", {}).get("source_record_id") == "filename_stem":
            found.add(definition.get("source", path.stem))
    return frozenset(found)


def _matches_source_record_filter(
    source: str | None,
    source_record_id: str | None,
    filters: set[str],
    message_derived_sources: frozenset[str],
) -> bool:
    if not source_record_id:
        return False
    if source_record_id in filters:
        return True


    if source not in message_derived_sources:
        return False
    return any(
        re.fullmatch(rf"{re.escape(message_id)}-\d+", source_record_id)
        for message_id in filters
    )


def _infer_scope(record: CanonicalTransaction) -> str | None:
    merchant_upper = record.merchant_name.upper()
    source_record_upper = record.source_record_id.upper()

    if record.source in JCB_SCOPE_SOURCES:
        return "personal" if "DEMO_PERSONAL" in merchant_upper else "shared"

    if record.source in NL_SCOPE_SOURCES:
        share_markers = ("SHARE", "SHARED", "SHARIN")
        has_share_marker = any(marker in merchant_upper for marker in share_markers) or any(
            marker in source_record_upper for marker in share_markers
        )
        return "shared" if has_share_marker else "personal"

    if record.source == "manual_dashboard_v1":
        return "personal"


    if record.source in HOUSEHOLD_SCOPE_SOURCES:
        return "shared"

    return None


def _legacy_mail_record_ids(root: Path) -> dict[str, str]:
    source_definition = load_source_definition("mail_jcb_notice_v1", root)
    patterns = source_definition.get("patterns", {})
    imports_dir = root / "imports" / "mail_jcb_notice_v1"
    if not imports_dir.exists():
        return {}

    mapping: dict[str, str] = {}
    for path in imports_dir.glob("*.txt"):
        text = path.read_text(encoding="utf-8")
        values = {
            key: _match(pattern, text)
            for key, pattern in patterns.items()
        }
        seed = f"{source_definition['source']}|{values}"
        legacy_id = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]
        mapping[legacy_id] = path.stem
    return mapping


def _load_reconciliation_configs(root: Path) -> list[dict] | None:
    path = root / "metadata" / "mappings" / "reconciliation_sources.yaml"
    if not path.exists():
        return None
    configs = load_mapping("reconciliation_sources", root).get("reconciliations") or []


    for config in configs:
        for source in config.get("csv_sources", []):
            period = load_source_definition(source, root).get("payment", {}).get("billing_period")
            if period:
                config.setdefault("billing_period", period)
                break
    return configs


def _match(pattern: str, text: str) -> str:
    match = re.search(pattern, text, flags=re.MULTILINE)
    return match.group("value").strip() if match else ""


def datetime_from_iso(value: str):
    from datetime import datetime

    if "T" in value or " " in value:
        return datetime.fromisoformat(value)
    return datetime.fromisoformat(f"{value}T00:00:00")


def decimal_from_value(value):
    from decimal import Decimal

    return Decimal(str(value))
