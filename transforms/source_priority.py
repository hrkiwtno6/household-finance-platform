from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from core.models import CanonicalTransaction


DEFAULT_NEAR_DATE_WINDOW_DAYS = 3

ADOPT_CSV_WITH_MAIL_TIME = "ADOPT_CSV_WITH_MAIL_TIME"
ADOPT_CSV_ONLY = "ADOPT_CSV_ONLY"

@dataclass(frozen=True)
class MatchOutcome:
    """One CSV row and the notice it accounts for, if any."""

    action: str
    csv_record: CanonicalTransaction
    mail_candidates: tuple[CanonicalTransaction, ...]
    reason: str
    date_offset_days: int | None = None
    # Every notice and every row that competed for this pairing, this one's
    # included. When either holds more than one, which notice went to which row
    # was settled by order or by distance rather than by anything the rows say.
    competing_mails: tuple[CanonicalTransaction, ...] = ()
    competing_rows: tuple[CanonicalTransaction, ...] = ()


@dataclass(frozen=True)
class ReconciliationPlan:
    card_id: str
    outcomes: tuple[MatchOutcome, ...]
    mail_only: tuple[CanonicalTransaction, ...]


def build_reconciliation_plan(
    mail_records: list[CanonicalTransaction],
    csv_records: list[CanonicalTransaction],
    config: dict[str, Any],
) -> ReconciliationPlan:
    """Match CSV rows against mail notices in stages, widening only for leftovers.

    Every CSV row is adopted: the statement is what was charged. Matching only
    decides which notice each row accounts for, so that notice is not counted a
    second time and the row can borrow its time of day. A notice nothing accounts
    for is left for the caller to report, never a reason to stop.

    Resolving the exact-date matches first and taking them out of the pool is what
    keeps the wider date window from turning common amounts into ambiguity, so the
    merchant name is never needed as a match key.
    """
    match_fields = config["match_key"]
    window = int(config.get("near_date_window_days", DEFAULT_NEAR_DATE_WINDOW_DAYS))

    csv_by_key: defaultdict[tuple[Any, ...], list[CanonicalTransaction]] = defaultdict(list)
    for record in csv_records:
        csv_by_key[_match_key(record, match_fields)].append(record)
    mail_by_key: defaultdict[tuple[Any, ...], list[CanonicalTransaction]] = defaultdict(list)
    for record in mail_records:
        mail_by_key[_match_key(record, match_fields)].append(record)

    outcomes: list[MatchOutcome] = []
    settled_csv: set[int] = set()
    settled_mail: set[int] = set()

    for key in sorted(csv_by_key, key=_sort_key):
        candidates = mail_by_key.get(key, [])
        if not candidates:
            continue
        rows = sorted(csv_by_key[key], key=lambda record: record.source_record_id)
        mails = sorted(candidates, key=lambda record: (record.occurred_at, record.source_record_id))
        if len(rows) == 1 and len(mails) == 1:
            outcomes.append(
                MatchOutcome(
                    action=ADOPT_CSV_WITH_MAIL_TIME,
                    csv_record=rows[0],
                    mail_candidates=(mails[0],),
                    reason="same date and amount, one candidate",
                    date_offset_days=0,
                )
            )
            settled_csv.update(id(row) for row in rows)
            settled_mail.update(id(mail) for mail in mails)
            continue
        elif len(rows) >= len(mails):
            # The statement is the record of what happened, so every csv row is kept.
            # Only the notice times are handed out, in order, and the leftover rows fall
            # through to the wider pass.
            for row, mail in zip(rows, mails):
                outcomes.append(
                    MatchOutcome(
                        action=ADOPT_CSV_WITH_MAIL_TIME,
                        csv_record=row,
                        mail_candidates=(mail,),
                        reason=f"same date and amount, {len(rows)} rows paired with {len(mails)} notices in order",
                        date_offset_days=0,
                        competing_mails=tuple(mails),
                        competing_rows=tuple(rows),
                    )
                )
            settled_csv.update(id(row) for row in rows[: len(mails)])
            settled_mail.update(id(mail) for mail in mails)
            continue
        else:
            # More notices than csv rows. The statement is what was charged, so each
            # row takes one notice and the rest stay unaccounted for; they surface as
            # discrepancies rather than stopping the import.
            for row, mail in zip(rows, mails):
                outcomes.append(
                    MatchOutcome(
                        action=ADOPT_CSV_WITH_MAIL_TIME,
                        csv_record=row,
                        mail_candidates=(mail,),
                        reason=f"same date and amount, {len(rows)} rows against {len(mails)} notices, paired in order",
                        date_offset_days=0,
                        competing_mails=tuple(mails),
                        competing_rows=tuple(rows),
                    )
                )
            settled_csv.update(id(row) for row in rows)
            settled_mail.update(id(mail) for mail in mails[: len(rows)])
            continue

    remaining_csv = [record for record in csv_records if id(record) not in settled_csv]
    remaining_mail = [record for record in mail_records if id(record) not in settled_mail]
    taken_mail: set[int] = set()

    for record in sorted(remaining_csv, key=lambda item: (item.occurred_at, item.source_record_id)):
        within_window = [
            mail
            for mail in remaining_mail
            if _near_date_key(mail, match_fields) == _near_date_key(record, match_fields)
            and abs((mail.occurred_at.date() - record.occurred_at.date()).days) <= window
        ]
        candidates = [mail for mail in within_window if id(mail) not in taken_mail]
        if candidates:
            # Several notices can sit within the window. Take the nearest in time;
            # the others are left unaccounted for and reported.
            mail = min(
                candidates,
                key=lambda item: (
                    abs((item.occurred_at.date() - record.occurred_at.date()).days),
                    item.occurred_at,
                    item.source_record_id,
                ),
            )
            offset = (mail.occurred_at.date() - record.occurred_at.date()).days
            taken_mail.add(id(mail))
            # The rows that could have taken one of these notices. Rows are served in
            # date order, so any of them may have been passed over for this one.
            rivals = [
                other
                for other in remaining_csv
                if _near_date_key(other, match_fields) == _near_date_key(record, match_fields)
                and any(abs((item.occurred_at.date() - other.occurred_at.date()).days) <= window for item in within_window)
            ]
            outcomes.append(
                MatchOutcome(
                    action=ADOPT_CSV_WITH_MAIL_TIME,
                    csv_record=record,
                    mail_candidates=(mail,),
                    reason=(
                        f"same amount, notice date differs by {offset:+d} day(s)"
                        + (f", nearest of {len(candidates)}" if len(candidates) > 1 else "")
                    ),
                    date_offset_days=offset,
                    competing_mails=tuple(within_window),
                    competing_rows=tuple(rivals),
                )
            )
        else:
            outcomes.append(
                MatchOutcome(
                    action=ADOPT_CSV_ONLY,
                    csv_record=record,
                    mail_candidates=(),
                    reason="no notice for this amount",
                )
            )

    mail_only = tuple(
        record
        for record in sorted(remaining_mail, key=lambda item: (item.occurred_at, item.source_record_id))
        if id(record) not in taken_mail
    )
    # Report the outcomes in statement order so the plan reads like the CSV.
    csv_order = {id(record): index for index, record in enumerate(csv_records)}
    outcomes.sort(key=lambda outcome: csv_order.get(id(outcome.csv_record), len(csv_order)))
    return ReconciliationPlan(
        card_id=str(config.get("card_id", "")),
        outcomes=tuple(outcomes),
        mail_only=mail_only,
    )


def _match_key(record: CanonicalTransaction, fields: Iterable[str]) -> tuple[Any, ...]:
    values: list[Any] = []
    for field in fields:
        if field == "account_id":
            values.append(record.account_id)
        elif field == "date":
            values.append(record.occurred_at.date().isoformat())
        elif field == "abs_amount":
            values.append(abs(record.amount))
        elif field == "amount":
            values.append(record.amount)
        elif field == "currency":
            values.append(record.currency)
        elif field == "merchant_name":
            values.append(record.merchant_name)
        else:
            raise ValueError(f"unsupported reconciliation match key field: {field}")
    return tuple(values)


def _near_date_key(record: CanonicalTransaction, fields: Iterable[str]) -> tuple[Any, ...]:
    """The match key without the date, used when widening to a date window."""
    return _match_key(record, [field for field in fields if field != "date"])


def _sort_key(key: tuple[Any, ...]) -> tuple[str, ...]:
    return tuple(str(value) for value in key)
