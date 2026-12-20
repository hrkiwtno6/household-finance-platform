from __future__ import annotations

from functools import lru_cache
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np
from core.config import project_root


class Embedder(Protocol):
    def encode(self, texts: list[str]) -> np.ndarray:
        ...


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str, cache_folder: str | None = None, device: str | None = None):
        self.model_name = model_name
        self.cache_folder = _resolve_cache_folder(cache_folder)
        self.device = device
        self._model = _load_sentence_transformer(model_name, self.cache_folder, device)

    def encode(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self._model.encode(texts, normalize_embeddings=True))


@lru_cache(maxsize=4)
def _load_sentence_transformer(
    model_name: str,
    cache_folder: str | None = None,
    device: str | None = None,
):
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:
        raise RuntimeError(
            "sentence-transformers is not installed. Install finance-platform embedding dependencies first."
        ) from exc

    kwargs = {}
    if cache_folder:
        kwargs["cache_folder"] = cache_folder
    if device:
        kwargs["device"] = device
    try:
        return SentenceTransformer(model_name, **kwargs)
    except Exception as exc:
        raise RuntimeError(f"failed to load sentence-transformer model '{model_name}'") from exc


def _resolve_cache_folder(cache_folder: str | None) -> str | None:
    if not cache_folder:
        return None
    path = Path(cache_folder)
    if path.is_absolute():
        return str(path)
    return str((project_root() / path).resolve())


@dataclass(frozen=True)
class EmbeddingMatch:
    category: str
    cashflow_group: str
    score: float
    example: str
    needs_review: bool
    status: str


class EmbeddingClassifier:
    def __init__(
        self,
        config: dict,
        embedder: Embedder | None = None,
        positive_examples_by_category: dict[str, list[str]] | None = None,
    ):
        self.config = config
        self.embedder = embedder
        self.positive_examples_by_category = positive_examples_by_category or {}
        self._embedding_index: tuple[np.ndarray, list[dict], list[str]] | None = None

    def classify(self, merchant_name: str, blocked_categories: set[str] | None = None) -> EmbeddingMatch | None:
        return self.classify_many([merchant_name], [blocked_categories or set()])[0]

    def classify_many(
        self,
        merchant_names: list[str],
        blocked_categories_by_merchant: list[set[str] | None] | None = None,
    ) -> list[EmbeddingMatch | None]:
        example_vectors, category_rows, example_texts = self._embedding_assets()
        if not category_rows:
            return [None for _ in merchant_names]

        if not merchant_names:
            return []

        blocked_categories_by_merchant = blocked_categories_by_merchant or [set() for _ in merchant_names]
        query_vectors = self._encode(merchant_names)
        return [
            self._classify_from_scores(
                np.dot(example_vectors, query_vector),
                category_rows,
                example_texts,
                blocked_categories or set(),
            )
            for query_vector, blocked_categories in zip(query_vectors, blocked_categories_by_merchant)
        ]

    def _classify_from_scores(
        self,
        scores: np.ndarray,
        category_rows: list[dict],
        example_texts: list[str],
        blocked_categories: set[str],
    ) -> EmbeddingMatch | None:
        best_per_category: dict[str, tuple[float, str, dict]] = {}
        for score, category_row, example_text in zip(scores.tolist(), category_rows, example_texts):
            if category_row["key"] in blocked_categories:
                continue
            current = best_per_category.get(category_row["key"])
            if current is None or score > current[0]:
                best_per_category[category_row["key"]] = (float(score), example_text, category_row)

        ranked = sorted(best_per_category.values(), key=lambda item: item[0], reverse=True)
        if not ranked:
            return None

        top_score, top_example, top_row = ranked[0]
        second_score = ranked[1][0] if len(ranked) > 1 else None

        embedding_config = self.config.get("embedding", {})
        min_similarity = float(embedding_config.get("min_similarity", 0.46))
        min_margin = float(embedding_config.get("min_margin", 0.03))
        strong_similarity = float(embedding_config.get("strong_similarity", 0.60))


        if top_score < min_similarity:
            return EmbeddingMatch(
                category="uncategorized",
                cashflow_group="variable_expense",
                score=top_score,
                example=top_example,
                needs_review=True,
                status="low_confidence",
            )

        if second_score is not None and (top_score - second_score) < min_margin and top_score < strong_similarity:
            return EmbeddingMatch(
                category="uncategorized",
                cashflow_group="variable_expense",
                score=top_score,
                example=top_example,
                needs_review=True,
                status="ambiguous",
            )

        return EmbeddingMatch(
            category=top_row["key"],
            cashflow_group=top_row.get("cashflow_group", "variable_expense"),
            score=top_score,
            example=top_example,
            needs_review=False,
            status="classified",
        )

    def _embedding_assets(self) -> tuple[np.ndarray, list[dict], list[str]]:
        if self._embedding_index is None:
            category_rows: list[dict] = []
            example_texts: list[str] = []
            for category_row in self.config.get("categories", []):
                seeds: list[str] = []
                seeds.extend(str(seed).strip() for seed in category_row.get("labels", []))
                seeds.extend(str(seed).strip() for seed in category_row.get("examples", []))
                seeds.extend(
                    str(seed).strip()
                    for seed in self.positive_examples_by_category.get(category_row["key"], [])
                )
                seeds.append(str(category_row["key"]).strip())
                seeds.append(str(category_row.get("description", "")).strip())
                seen: set[str] = set()
                for seed in seeds:
                    if not seed or seed in seen:
                        continue
                    seen.add(seed)
                    category_rows.append(category_row)
                    example_texts.append(seed)
            if not example_texts:
                self._embedding_index = (np.empty((0, 0)), category_rows, example_texts)
            else:
                self._embedding_index = (self._encode(example_texts), category_rows, example_texts)
        return self._embedding_index

    def _encode(self, texts: list[str]) -> np.ndarray:
        embedder = self.embedder
        if embedder is None:
            model_config = self.config.get("model", {})
            embedder = SentenceTransformerEmbedder(
                model_config["name"],
                cache_folder=model_config.get("cache_folder"),
                device=model_config.get("device"),
            )
            self.embedder = embedder
        return embedder.encode(texts)
