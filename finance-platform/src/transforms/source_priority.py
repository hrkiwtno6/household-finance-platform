from __future__ import annotations

import calendar
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from core.models import CanonicalTransaction


DEFAULT_NEAR_DATE_WINDOW_DAYS = 3

DEFAULT_RECONCILIATION_CONFIGS = [
    {
        "card_id": "jcb",
        "mail_sources": ["mail_jcb_notice_v1"],
        "csv_sources": ["jcb_meisai_csv_v1"],
        "match_key": ["account_id", "date", "amount", "currency"],
        "near_date_window_days": DEFAULT_NEAR_DATE_WINDOW_DAYS,
    },
    {
        "card_id": "nl",
        "mail_sources": ["mail_nl_notice_v1"],
        "csv_sources": ["nl_csv_v1"],
        "match_key": ["account_id", "date", "amount", "currency"],
        "near_date_window_days": DEFAULT_NEAR_DATE_WINDOW_DAYS,
    },
]

ADOPT_CSV_WITH_MAIL_TIME = "ADOPT_CSV_WITH_MAIL_TIME"
ADOPT_CSV_ONLY = "ADOPT_CSV_ONLY"


SETTLED = "settled"
PRELIMINARY = "preliminary"
UNRECONCILED = "unreconciled"


@dataclass(frozen=True)
class MatchOutcome:

    action: str
    csv_record: CanonicalTransaction
    mail_candidates: tuple[CanonicalTransaction, ...]
    reason: str
    date_offset_days: int | None = None


    competing_mails: tuple[CanonicalTransaction, ...] = ()
    competing_rows: tuple[CanonicalTransaction, ...] = ()


@dataclass(frozen=True)
class NoticeLink:


    notice_transaction_id: str
    pairing_notice_ids: tuple[str, ...]
    pairing_row_ids: tuple[str, ...]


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

    csv_order = {id(record): index for index, record in enumerate(csv_records)}
    outcomes.sort(key=lambda outcome: csv_order.get(id(outcome.csv_record), len(csv_order)))
    return ReconciliationPlan(
        card_id=str(config.get("card_id", "")),
        outcomes=tuple(outcomes),
        mail_only=mail_only,
    )


def deduplicate_canonical_records(
    records: Iterable[CanonicalTransaction],
    reconciliation_configs: Iterable[dict[str, Any]] | None = None,
) -> list[CanonicalTransaction]:


    return reconcile_canonical_records(records, reconciliation_configs)[0]


def reconcile_canonical_records(
    records: Iterable[CanonicalTransaction],
    reconciliation_configs: Iterable[dict[str, Any]] | None = None,
) -> tuple[list[CanonicalTransaction], dict[str, NoticeLink]]:
    configs = _normalize_reconciliation_configs(reconciliation_configs)
    unique_by_source_record: dict[tuple[str, str], CanonicalTransaction] = {}
    for record in records:
        key = (record.source, record.source_record_id)
        existing = unique_by_source_record.get(key)
        if existing is None or _is_better_source_record(record, existing):
            unique_by_source_record[key] = record

    records = list(unique_by_source_record.values())
    reconciled_csv_by_key: dict[tuple[str, str, str, str], CanonicalTransaction | None] = {}
    replaced_mail_keys: set[tuple[str, str, str, str]] = set()
    notice_links: dict[str, NoticeLink] = {}
    mail_sources = reconciliation_mail_sources(configs)
    csv_sources = reconciliation_csv_sources(configs)
    covered_by_source: dict[str, list[tuple[date, date]]] = {}
    for config in configs:
        mail_records = [record for record in records if record.source in config["mail_sources"]]
        csv_records = [record for record in records if record.source in config["csv_sources"]]
        config_csv_by_key, config_mail_keys, config_links = _reconcile_csv_with_mail(
            mail_records, csv_records, config
        )
        reconciled_csv_by_key.update(config_csv_by_key)
        replaced_mail_keys.update(config_mail_keys)
        notice_links.update(config_links)
        windows = _covered_windows(csv_records, config.get("billing_period"))
        for source in config["mail_sources"]:
            covered_by_source[source] = windows

    reconciled: list[CanonicalTransaction] = []
    for record in records:
        if record.source in mail_sources:
            if _reconciliation_key(record) in replaced_mail_keys:
                continue
            covered = _is_covered(record.occurred_at.date(), covered_by_source.get(record.source, []))
            reconciled.append(
                replace(record, settlement_status=UNRECONCILED if covered else PRELIMINARY)
            )
            continue
        if record.source in csv_sources:
            key = _reconciliation_key(record)
            if key in reconciled_csv_by_key:
                replacement = reconciled_csv_by_key[key]
                if replacement is not None:
                    reconciled.append(replace(replacement, settlement_status=SETTLED))
                continue
            reconciled.append(replace(record, settlement_status=SETTLED))
            continue
        reconciled.append(record)
    deduplicated = _deduplicate_by_transaction_id(reconciled, configs)
    surviving = {record.transaction_id for record in deduplicated}
    return deduplicated, {
        transaction_id: link for transaction_id, link in notice_links.items() if transaction_id in surviving
    }


def _covered_windows(
    csv_records: list[CanonicalTransaction],
    billing_period: dict[str, Any] | None,
) -> list[tuple[date, date]]:


    windows: set[tuple[date, date]] = set()
    for record in csv_records:
        windows.add(_billing_window_containing(record.occurred_at.date(), billing_period))
    return sorted(windows)


def _is_covered(day: date, windows: list[tuple[date, date]]) -> bool:
    return any(start <= day <= end for start, end in windows)


def _billing_window_containing(day: date, billing_period: dict[str, Any] | None) -> tuple[date, date]:


    if not billing_period:
        last = calendar.monthrange(day.year, day.month)[1]
        return date(day.year, day.month, 1), date(day.year, day.month, last)

    for shift in range(-1, 4):
        payment_month = _shift_month(date(day.year, day.month, 1), shift)
        start = _period_edge(payment_month, billing_period["start_month_offset"], billing_period["start_day"])
        end = _period_edge(payment_month, billing_period["end_month_offset"], billing_period["end_day"])
        if start <= day <= end:
            return start, end
    last = calendar.monthrange(day.year, day.month)[1]
    return date(day.year, day.month, 1), date(day.year, day.month, last)


def _shift_month(first_of_month: date, months: int) -> date:
    index = first_of_month.year * 12 + (first_of_month.month - 1) + months
    return date(index // 12, index % 12 + 1, 1)


def _period_edge(payment_month: date, month_offset: int, day_spec: Any) -> date:
    month = _shift_month(payment_month, int(month_offset))
    last = calendar.monthrange(month.year, month.month)[1]
    day_number = last if day_spec == "last" else min(int(day_spec), last)
    return date(month.year, month.month, day_number)


def reconciliation_mail_sources(configs: Iterable[dict[str, Any]] | None = None) -> set[str]:
    normalized = _normalize_reconciliation_configs(configs)
    return {source for config in normalized for source in config["mail_sources"]}


def reconciliation_csv_sources(configs: Iterable[dict[str, Any]] | None = None) -> set[str]:
    normalized = _normalize_reconciliation_configs(configs)
    return {source for config in normalized for source in config["csv_sources"]}


def _reconcile_csv_with_mail(
    mail_records: list[CanonicalTransaction],
    csv_records: list[CanonicalTransaction],
    config: dict[str, Any],
) -> tuple[
    dict[tuple[str, str, str, str], CanonicalTransaction | None],
    set[tuple[str, str, str, str]],
    dict[str, NoticeLink],
]:
    plan = build_reconciliation_plan(mail_records, csv_records, config)
    csv_to_keep: dict[tuple[str, str, str, str], CanonicalTransaction | None] = {}
    replaced_mail_keys: set[tuple[str, str, str, str]] = set()
    links: dict[str, NoticeLink] = {}
    for outcome in plan.outcomes:
        csv_key = _reconciliation_key(outcome.csv_record)
        if outcome.action == ADOPT_CSV_WITH_MAIL_TIME:
            mail = outcome.mail_candidates[0]
            csv_to_keep[csv_key] = _merge_csv_detail_with_mail_time(outcome.csv_record, mail)
            replaced_mail_keys.add(_reconciliation_key(mail))
            links[outcome.csv_record.transaction_id] = NoticeLink(
                notice_transaction_id=mail.transaction_id,
                pairing_notice_ids=tuple(
                    sorted({item.transaction_id for item in outcome.competing_mails or (mail,)})
                ),
                pairing_row_ids=tuple(
                    sorted({item.transaction_id for item in outcome.competing_rows or (outcome.csv_record,)})
                ),
            )
        else:
            csv_to_keep[csv_key] = outcome.csv_record
    return csv_to_keep, replaced_mail_keys, links


def _merge_csv_detail_with_mail_time(
    csv_record: CanonicalTransaction,
    mail_record: CanonicalTransaction,
) -> CanonicalTransaction:
    return replace(
        csv_record,
        occurred_at=mail_record.occurred_at,
    )


def _deduplicate_by_transaction_id(
    records: Iterable[CanonicalTransaction],
    configs: Iterable[dict[str, Any]],
) -> list[CanonicalTransaction]:
    by_transaction: dict[str, CanonicalTransaction] = {}
    for record in records:
        existing = by_transaction.get(record.transaction_id)
        if existing is None or _source_priority(record.source, configs) < _source_priority(existing.source, configs):
            by_transaction[record.transaction_id] = record
    return list(by_transaction.values())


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
    return _match_key(record, [field for field in fields if field != "date"])


def _sort_key(key: tuple[Any, ...]) -> tuple[str, ...]:
    return tuple(str(value) for value in key)


def _reconciliation_key(record: CanonicalTransaction) -> tuple[str, str, str, str]:
    return (
        record.source,
        record.source_record_id,
        record.transaction_id,
        record.occurred_at.isoformat(),
    )


def _source_priority(source: str, configs: Iterable[dict[str, Any]] | None = None) -> int:
    mail_sources = reconciliation_mail_sources(configs)
    csv_sources = reconciliation_csv_sources(configs)
    if source in mail_sources:
        return 10
    if source in csv_sources:
        return 20
    return 100


def _is_better_source_record(candidate: CanonicalTransaction, existing: CanonicalTransaction) -> bool:
    candidate_priority = _source_priority(candidate.source)
    existing_priority = _source_priority(existing.source)
    if candidate_priority != existing_priority:
        return candidate_priority < existing_priority

    candidate_has_time = _has_non_midnight_time(candidate)
    existing_has_time = _has_non_midnight_time(existing)
    if candidate_has_time != existing_has_time:
        return candidate_has_time

    return False


def _has_non_midnight_time(record: CanonicalTransaction) -> bool:
    return any((record.occurred_at.hour, record.occurred_at.minute, record.occurred_at.second, record.occurred_at.microsecond))


def _normalize_reconciliation_configs(configs: Iterable[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for config in configs or DEFAULT_RECONCILIATION_CONFIGS:
        normalized.append(
            {
                "card_id": config["card_id"],
                "mail_sources": set(config.get("mail_sources", [])),
                "csv_sources": set(config.get("csv_sources", [])),
                "match_key": tuple(config.get("match_key", ["account_id", "date", "amount", "currency"])),
                "near_date_window_days": int(
                    config.get("near_date_window_days", DEFAULT_NEAR_DATE_WINDOW_DAYS)
                ),
                "billing_period": config.get("billing_period"),
            }
        )
    return normalized
