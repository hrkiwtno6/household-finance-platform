from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from classification.category_feedback_store import build_category_feedback_knowledge_from_rows
from core.config import load_mapping, load_source_definition
from core.source_files import logical_stem
from ingestion.entry_rules import WHITELIST_OPTION, source_definition_with_entry_rules
from ingestion.storage_factory import canonical_writer_from_environment
from parsers.registry import get_parser
from staging.services import validate_required_fields
from transforms.canonicalize import canonicalize
from transforms.deduplicate import deduplicate
from transforms.normalize_merchant import normalize_merchant


def load_classification_inputs(root: Path, *, feedback_rows: list[dict]) -> dict:


    return {
        "merchant_aliases": load_mapping("merchant_aliases", root),
        "category_rules": load_mapping("category_rules", root),
        "category_embeddings": load_mapping("category_embeddings", root),
        "feedback_knowledge": build_category_feedback_knowledge_from_rows(feedback_rows),
    }


def build_batch_records(
    raw_path: Path,
    source_definition: dict,
    classification_inputs: dict,
    *,
    owner_user_id: str | None = None,
) -> tuple[str, list, list]:
    parser_name = source_definition.get("parser")
    if not parser_name:


        raise ValueError(f"{source_definition['source']} declares no parser, so nothing here can take it in")
    parser = get_parser(parser_name)
    staging_records = parser.parse(raw_path, source_definition)
    if owner_user_id:
        staging_records = [replace(record, owner_user_id=owner_user_id) for record in staging_records]
    validate_required_fields(staging_records)
    batch_id = logical_stem(raw_path, source_definition)
    canonical_records = deduplicate(
        canonicalize(
            record,
            source_definition,
            classification_inputs["merchant_aliases"],
            classification_inputs["category_rules"],
            embedding_config=classification_inputs["category_embeddings"],
            feedback_knowledge=classification_inputs["feedback_knowledge"],
        )
        for record in staging_records
    )
    return batch_id, staging_records, canonical_records


def rebuild_source_exports_batch(
    inputs: list[dict],
    root: Path,
    canonical_writer,
    *,
    feedback_rows: list[dict],
    entry_rules: dict | None = None,
) -> list[dict]:


    if not inputs:
        return []

    classification_inputs = load_classification_inputs(root, feedback_rows=feedback_rows)
    prepared = []
    outcomes = []
    for item in inputs:
        try:
            source = item["source"]
            raw_path = item["raw_path"]
            source_definition = source_definition_with_entry_rules(
                load_source_definition(source, root), entry_rules
            )
            batch_id, staging_records, canonical_records = build_batch_records(
                raw_path,
                source_definition,
                classification_inputs,
                owner_user_id=item.get("owner_user_id"),
            )
            if not canonical_records:
                if WHITELIST_OPTION not in source_definition.get("options", {}):
                    raise ValueError(f"expected at least 1 canonical row for {item.get('key', batch_id)}, got 0")


                outcomes.append({"key": item.get("key"), "canonical_row": None, "result": {
                    "staging_records": 0, "canonical_records": 0, "canonical_path": None,
                }})
                continue
            prepared.append((item, source, batch_id, staging_records, canonical_records))
            outcomes.append(None)
        except Exception as exc:
            outcomes.append({"key": item.get("key"), "error": exc})

    if not prepared:
        return outcomes

    canonical_paths = canonical_writer_from_environment(canonical_writer).save_batches([
        (source, records, batch_id) for _item, source, batch_id, _staging, records in prepared
    ])
    successes = iter([
        {
            "key": item.get("key"), "canonical_row": canonical_records[0].to_dict(),
            "result": {
                "staging_records": len(staging_records), "canonical_records": len(canonical_records),
                "canonical_path": str(canonical_path),
            },
        }
        for (item, _source, _batch_id, staging_records, canonical_records), canonical_path
        in zip(prepared, canonical_paths)
    ])
    return [next(successes) if outcome is None else outcome for outcome in outcomes]
