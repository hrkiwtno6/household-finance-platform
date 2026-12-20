

from __future__ import annotations

from src.modules.transactions.repository import PostgresTransactionRepository


def confirmed_line_item_truth(connection, *, group_id: str) -> list[dict]:
    repository = PostgresTransactionRepository(connection)
    lines = repository.list_confirmed_line_items(group_id=group_id)
    if not lines:
        return []

    merchants = _merchants(connection, {line["transaction_id"] for line in lines})
    rows = []
    for line in lines:
        rows.append({

            "image": f"{line['transaction_id']}#{line['line_number']}",
            "merchant_name": merchants.get(line["transaction_id"], ""),

            "amount": line["amount"],
            "line_items": [{"name": line["name"]}],

            "category_key": line["category"],
            "ai_category": line["ai_category"],
            "ai_confidence": line["ai_confidence"],
            "ai_model": line["ai_model"],
            "ai_prompt_version": line["ai_prompt_version"],
            "category_source": line["category_source"],
            "confirmed_at": line["confirmed_at"].isoformat() if line["confirmed_at"] else None,
        })
    return rows


def _merchants(connection, transaction_ids: set[str]) -> dict[str, str]:
    cursor = connection.cursor()
    cursor.execute(
        "SELECT transaction_id, merchant FROM transaction_details "
        "WHERE transaction_id = ANY(%s)",
        (list(transaction_ids),),
    )
    return {row[0]: row[1] or "" for row in cursor.fetchall()}
