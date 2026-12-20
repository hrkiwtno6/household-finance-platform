from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from classification.category_feedback_store import CategoryFeedbackKnowledge
from classification.cashflow_classifier import default_cashflow, expense_default
from classification.embedding_classifier import Embedder, EmbeddingClassifier
from classification.rules_engine import match_rule


@dataclass(frozen=True)
class CategoryDecision:
    category: str
    cashflow_group: str
    source: str
    score: float | None = None
    needs_review: bool = False


def classify_transaction(
    merchant_name: str,
    amount: Decimal,
    rules_config: dict,
    embedding_config: dict | None = None,
    embedder: Embedder | None = None,
    embedding_classifier: EmbeddingClassifier | None = None,
    feedback_knowledge: CategoryFeedbackKnowledge | None = None,
) -> CategoryDecision:
    feedback_knowledge = feedback_knowledge or CategoryFeedbackKnowledge()
    learned_category = feedback_knowledge.learned_category_by_merchant.get(merchant_name)
    blocked_categories = feedback_knowledge.blocked_categories_by_merchant.get(merchant_name, set())
    if learned_category:
        if learned_category not in blocked_categories:
            return CategoryDecision(
                category=learned_category,
                cashflow_group=_cashflow_group_for_category(learned_category, rules_config, embedding_config),
                source="feedback_success",
                score=1.0,
                needs_review=False,
            )

    if blocked_categories:
        return CategoryDecision(
            category="uncategorized",
            cashflow_group=rules_config.get("defaults", {}).get("expense", {}).get("cashflow_group", "variable_expense"),
            source="feedback_failure",
            score=None,
            needs_review=True,
        )

    rule_match = match_rule(merchant_name, rules_config)
    if rule_match and rule_match["category"] not in blocked_categories:
        return CategoryDecision(
            category=rule_match["category"],
            cashflow_group=rule_match["cashflow_group"],
            source="rule",
            score=1.0,
            needs_review=False,
        )

    if embedding_config:
        try:
            classifier = embedding_classifier or EmbeddingClassifier(
                embedding_config,
                embedder=embedder,
                positive_examples_by_category=feedback_knowledge.positive_examples_by_category,
            )
            embedding_match = classifier.classify(merchant_name, blocked_categories=blocked_categories)
        except RuntimeError:
            embedding_match = None
        if embedding_match:
            return _decision_from_embedding(embedding_match, rules_config)

    category, cashflow_group = default_cashflow(amount, rules_config)
    return CategoryDecision(
        category=category,
        cashflow_group=cashflow_group,
        source="default",
        score=None,
        needs_review=category == "uncategorized",
    )


def classify_transactions(
    rows: list[tuple[str, Decimal]],
    rules_config: dict,
    embedding_config: dict | None = None,
    embedder: Embedder | None = None,
    embedding_classifier: EmbeddingClassifier | None = None,
    feedback_knowledge: CategoryFeedbackKnowledge | None = None,
) -> list[CategoryDecision]:
    feedback_knowledge = feedback_knowledge or CategoryFeedbackKnowledge()
    decisions: list[CategoryDecision | None] = [None for _ in rows]
    embedding_candidates: list[tuple[int, str, set[str]]] = []

    for idx, (merchant_name, amount) in enumerate(rows):
        learned_category = feedback_knowledge.learned_category_by_merchant.get(merchant_name)
        blocked_categories = feedback_knowledge.blocked_categories_by_merchant.get(merchant_name, set())
        if learned_category and learned_category not in blocked_categories:
            decisions[idx] = CategoryDecision(
                category=learned_category,
                cashflow_group=_cashflow_group_for_category(learned_category, rules_config, embedding_config),
                source="feedback_success",
                score=1.0,
                needs_review=False,
            )
            continue

        if blocked_categories:
            decisions[idx] = CategoryDecision(
                category="uncategorized",
                cashflow_group=rules_config.get("defaults", {}).get("expense", {}).get(
                    "cashflow_group",
                    "variable_expense",
                ),
                source="feedback_failure",
                score=None,
                needs_review=True,
            )
            continue

        rule_match = match_rule(merchant_name, rules_config)
        if rule_match and rule_match["category"] not in blocked_categories:
            decisions[idx] = CategoryDecision(
                category=rule_match["category"],
                cashflow_group=rule_match["cashflow_group"],
                source="rule",
                score=1.0,
                needs_review=False,
            )
            continue

        if embedding_config:
            embedding_candidates.append((idx, merchant_name, blocked_categories))

    if embedding_candidates and embedding_config:
        try:
            classifier = embedding_classifier or EmbeddingClassifier(
                embedding_config,
                embedder=embedder,
                positive_examples_by_category=feedback_knowledge.positive_examples_by_category,
            )
            matches = classifier.classify_many(
                [candidate[1] for candidate in embedding_candidates],
                [candidate[2] for candidate in embedding_candidates],
            )
        except RuntimeError:
            matches = [None for _ in embedding_candidates]

        for (idx, _merchant_name, _blocked_categories), embedding_match in zip(embedding_candidates, matches):
            if embedding_match:
                decisions[idx] = _decision_from_embedding(embedding_match, rules_config)

    for idx, decision in enumerate(decisions):
        if decision is None:
            category, cashflow_group = default_cashflow(rows[idx][1], rules_config)
            decisions[idx] = CategoryDecision(
                category=category,
                cashflow_group=cashflow_group,
                source="default",
                score=None,
                needs_review=category == "uncategorized",
            )

    return [decision for decision in decisions if decision is not None]


def _decision_from_embedding(embedding_match, rules_config: dict) -> CategoryDecision:

    cashflow_group = embedding_match.cashflow_group
    if embedding_match.category == "uncategorized":
        cashflow_group = expense_default(rules_config)["cashflow_group"]
    return CategoryDecision(
        category=embedding_match.category,
        cashflow_group=cashflow_group,
        source=f"embedding_{embedding_match.status}",
        score=embedding_match.score,
        needs_review=embedding_match.needs_review,
    )


def _cashflow_group_for_category(category: str, rules_config: dict, embedding_config: dict | None) -> str:

    catalog_group = rules_config.get("cashflow_groups", {}).get(category)
    if catalog_group:
        return catalog_group
    for rule in rules_config.get("rules", []):
        if rule.get("category") == category and rule.get("cashflow_group"):
            return rule["cashflow_group"]
    for row in (embedding_config or {}).get("categories", []):
        if row.get("key") == category and row.get("cashflow_group"):
            return row["cashflow_group"]
    return "variable_expense"
