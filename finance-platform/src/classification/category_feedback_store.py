from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CategoryFeedbackKnowledge:
    by_merchant_category: dict[tuple[str, str], dict] = field(default_factory=dict)
    latest_by_merchant: dict[str, dict] = field(default_factory=dict)
    learned_category_by_merchant: dict[str, str] = field(default_factory=dict)
    blocked_categories_by_merchant: dict[str, set[str]] = field(default_factory=dict)
    positive_examples_by_category: dict[str, list[str]] = field(default_factory=dict)


def build_category_feedback_knowledge_from_rows(rows: list[dict]) -> CategoryFeedbackKnowledge:
    latest_by_merchant_category: dict[tuple[str, str], dict] = {}
    latest_by_merchant: dict[str, dict] = {}
    for row in rows:
        merchant = row.get("merchant_normalized") or row.get("merchant_name")
        category = row.get("category")
        if not merchant or not category:
            continue
        key = (merchant, category)
        current = latest_by_merchant_category.get(key)
        if current is None or row.get("updated_at", "") >= current.get("updated_at", ""):
            latest_by_merchant_category[key] = row
        latest_current = latest_by_merchant.get(merchant)
        if latest_current is None or row.get("updated_at", "") >= latest_current.get("updated_at", ""):
            latest_by_merchant[merchant] = row

    learned_candidates: dict[str, list[tuple[str, str]]] = {}
    blocked_categories: dict[str, set[str]] = {}
    positive_examples: dict[str, set[str]] = {}

    for (merchant, category), row in latest_by_merchant_category.items():
        status = row.get("status")
        updated_at = row.get("updated_at", "")
        if status == "success":
            learned_candidates.setdefault(merchant, []).append((updated_at, category))
            positive_examples.setdefault(category, set()).add(merchant)
        elif status == "failure":
            blocked_categories.setdefault(merchant, set()).add(category)

    learned_category_by_merchant = {
        merchant: sorted(candidates, reverse=True)[0][1]
        for merchant, candidates in learned_candidates.items()
    }
    positive_examples_by_category = {
        category: sorted(examples)
        for category, examples in positive_examples.items()
    }

    return CategoryFeedbackKnowledge(
        by_merchant_category=latest_by_merchant_category,
        latest_by_merchant=latest_by_merchant,
        learned_category_by_merchant=learned_category_by_merchant,
        blocked_categories_by_merchant=blocked_categories,
        positive_examples_by_category=positive_examples_by_category,
    )
