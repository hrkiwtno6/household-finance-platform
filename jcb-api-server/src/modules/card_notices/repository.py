from __future__ import annotations

from src.infrastructure.postgres import postgres_autocommit_connection


def holds_card(user_id: str, card_type_id: str, *, connection_factory=postgres_autocommit_connection) -> bool:


    with connection_factory() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT 1
            FROM user_credit_cards AS card
            JOIN card_types AS card_type
              ON card_type.card_type_id = card.card_type_id
             AND card_type.active = TRUE
            WHERE card.user_id = %s
              AND card.card_type_id = %s
              AND card.active = TRUE
            LIMIT 1
            """,
            (user_id, card_type_id),
        )
        return cursor.fetchone() is not None
