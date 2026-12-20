

from __future__ import annotations

import json
import math
import os
import re
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import MAXYEAR, MINYEAR, date, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from src.domain.calendar_months import OutsideCalendarError, month_text
from src.domain.storable_text import carries_unstorable_text

DEFAULT_FINANCE_PLATFORM_ROOT = "/app/finance-platform"
DEFINITIONS = ("metadata", "source_definitions")
CARD_ID = re.compile(r"[a-z][a-z0-9_]{0,31}")
DEFAULT_SORT_ORDER = 999


FIRST_OFFSET = -3
LAST_OFFSET = 1


CONTINUITY_FROM = date(2023, 1, 1)
CONTINUITY_MONTHS = 36


class SourceCardIndexError(Exception):


    def __init__(self, *args: object, cause_type: Optional[str] = None) -> None:
        super().__init__(*args)
        self.cause_type = cause_type


class UnresolvableSourceError(Exception):


    def __init__(self) -> None:
        super().__init__("source is not resolvable")


class UnknownCardError(Exception):

    def __init__(self) -> None:
        super().__init__("card is not configured")


@dataclass(frozen=True)
class SourceCard:
    card_id: str
    label: str
    display_name: str
    sort_order: int
    manual_entry_default: bool
    sources: Tuple[str, ...]
    payment: Mapping[str, Any] = field(hash=False, compare=False, repr=False)

    @property
    def withdrawal_day(self) -> Any:
        return self.payment.get("withdrawal_day")

    @property
    def billing_period(self) -> Mapping[str, Any]:
        return self.payment["billing_period"]


class SourceCardIndex:
    def __init__(self, cards: Tuple[SourceCard, ...], by_key: Dict[str, SourceCard]) -> None:
        self._cards = cards
        self._by_key = by_key
        self._by_id = {card.card_id: card for card in cards}

    @property
    def cards(self) -> Tuple[SourceCard, ...]:
        return self._cards

    def card_or_none(self, source: Optional[str]) -> Optional[SourceCard]:
        if not isinstance(source, str):
            return None
        return self._by_key.get(source.casefold())

    def card_for(self, source: Optional[str]) -> SourceCard:
        card = self.card_or_none(source)
        if card is None:
            raise UnresolvableSourceError()
        return card

    def find(self, card_id: Any) -> Optional[SourceCard]:
        if not isinstance(card_id, str) or CARD_ID.fullmatch(card_id) is None:
            return None
        return self._by_id.get(card_id)

    def entry(self, card_id: Any) -> SourceCard:
        card = self.find(card_id)
        if card is None:
            raise UnknownCardError()
        return card

    def label_of(self, source: Optional[str]) -> Optional[str]:
        card = self.card_or_none(source)
        return card.label if card is not None else None


def held_cards(index: SourceCardIndex, active_card_ids: Iterable[str]) -> List[SourceCard]:
    held = set(active_card_ids)
    return [card for card in index.cards if card.card_id in held]


def finance_platform_root() -> Path:
    return Path(os.getenv("FINANCE_PLATFORM_SOURCE_ROOT", DEFAULT_FINANCE_PLATFORM_ROOT))


def get_source_card_index() -> SourceCardIndex:
    return build_source_card_index(finance_platform_root())


def build_source_card_index(root: Path) -> SourceCardIndex:


    directory = Path(root).joinpath(*DEFINITIONS)
    by_key: Dict[str, Tuple[str, str]] = {}
    first: Dict[str, Tuple[str, Dict[str, Any], str]] = {}
    sources: Dict[str, List[str]] = {}

    for path in _listed_definitions(directory):
        stem = path.stem

        name = stem.encode("utf-8", "backslashreplace").decode("utf-8")
        document = _parse(path, name)
        payment = document.get("payment")
        if payment is None:
            continue
        if not isinstance(payment, dict):
            raise SourceCardIndexError(f"{name}: payment is not an object")

        card_id = payment.get("card_id")
        if card_id is None:
            raise SourceCardIndexError(f"{name}: payment.card_id is missing")
        if not isinstance(card_id, str) or CARD_ID.fullmatch(card_id) is None:
            raise SourceCardIndexError(f"{name}: payment.card_id is not a valid card id")

        default = payment.get("manual_entry_default", False)
        if not isinstance(default, bool):
            raise SourceCardIndexError(f"{name}: payment.manual_entry_default of {card_id} is not true or false")

        source = document.get("source") or stem
        if not isinstance(source, str):
            raise SourceCardIndexError(f"{name}: source is not a string")
        place = _unstorable_text_at(document)
        if place is None and carries_unstorable_text(source):
            place = "source (the file name)"
        if place is not None:
            raise SourceCardIndexError(
                f"{name}: {place} of {card_id} holds text that can be neither stored nor sent "
                "(a NUL or an unpaired surrogate)"
            )
        _check_payment(name, card_id, payment)
        label = payment["source_label"]


        written = json.dumps(payment, sort_keys=True, ensure_ascii=False)
        earlier = first.get(card_id)
        if earlier is None:
            first[card_id] = (name, payment, written)
            sources[card_id] = []
        elif earlier[2] != written:
            raise SourceCardIndexError(
                f"{name}: payment of card {card_id} differs from the one in {earlier[0]}"
            )
        sources[card_id].append(source)

        for identifier in (source, label, card_id):
            key = identifier.casefold()
            owner = by_key.get(key)
            if owner is None:
                by_key[key] = (card_id, name)
            elif owner[0] != card_id:
                raise SourceCardIndexError(
                    f"{name}: {identifier!r} of card {card_id} already names card {owner[0]} in {owner[1]}"
                )

    if not first:
        raise SourceCardIndexError(f"{directory}: no definition has a payment block, so there is no card")

    cards = tuple(
        sorted(
            (_card(card_id, payment, sources[card_id]) for card_id, (_, payment, _) in first.items()),
            key=lambda card: (card.sort_order, card.card_id),
        )
    )
    defaults = [card.card_id for card in cards if card.manual_entry_default]
    if len(defaults) > 1:
        raise SourceCardIndexError(
            "manual_entry_default is true for more than one card: " + ", ".join(defaults)
        )
    by_card = {card.card_id: card for card in cards}
    return SourceCardIndex(cards, {key: by_card[card_id] for key, (card_id, _) in by_key.items()})


def billing_boundary(payment_month: date, month_offset: int, day: Any) -> date:


    month = add_months(payment_month, int(month_offset))
    last = monthrange(month.year, month.month)[1]
    number = last if day == "last" else min(int(day), last)
    return date(month.year, month.month, number)


def add_months(value: date, months: int) -> date:


    month_index = value.year * 12 + value.month - 1 + months
    year, zero_based_month = divmod(month_index, 12)
    if not MINYEAR <= year <= MAXYEAR:
        raise OutsideCalendarError("the month is off the calendar")
    return date(year, zero_based_month + 1, 1)


def _listed_definitions(directory: Path) -> List[Path]:
    try:


        if not directory.is_dir():
            raise SourceCardIndexError(f"{directory}: the definitions directory does not exist")
        return sorted(directory.glob("*.yaml"))
    except OSError as exc:
        failure = SourceCardIndexError(
            f"{directory}: the definitions cannot be listed", cause_type=type(exc).__name__)
    raise failure from None


def _parse(path: Path, name: str) -> Dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        failure = SourceCardIndexError(
            f"{name}: the definition is not valid JSON", cause_type=type(exc).__name__)
    else:
        if not isinstance(document, dict):
            raise SourceCardIndexError(f"{name}: the definition is not an object")
        return document
    raise failure from None


def _unstorable_text_at(document: Dict[str, Any]) -> Optional[str]:


    pending: List[Tuple[str, Any]] = [("", document)]
    while pending:
        place, item = pending.pop()
        if isinstance(item, str):
            if carries_unstorable_text(item):
                return place
        elif isinstance(item, dict):
            for key, child in item.items():
                if carries_unstorable_text(key):
                    return f"a key of {place or 'the definition'}"
                pending.append((f"{place}.{key}" if place else str(key), child))
        elif isinstance(item, list):
            pending.extend((f"{place}[{position}]", child) for position, child in enumerate(item))
    return None


def _check_payment(name: str, card_id: str, payment: Dict[str, Any]) -> None:
    for key in ("source_label", "display_name", "withdrawal_bank_name", "withdrawal_bank_alias"):
        value = payment.get(key)
        if not isinstance(value, str) or not value.strip():
            raise SourceCardIndexError(f"{name}: payment.{key} of {card_id} is missing or blank")
    if not _is_day(payment.get("withdrawal_day")):
        raise SourceCardIndexError(f"{name}: payment.withdrawal_day of {card_id} is not a day from 1 to 31")
    if not _is_integer(payment.get("sort_order", DEFAULT_SORT_ORDER)):
        raise SourceCardIndexError(f"{name}: payment.sort_order of {card_id} is not an integer")
    if not _is_integer(payment.get("billing_month_offset")):
        raise SourceCardIndexError(f"{name}: payment.billing_month_offset of {card_id} is not an integer")
    _check_deposit_splits(name, card_id, payment.get("deposit_splits"))

    period = payment.get("billing_period")
    if not isinstance(period, dict):
        raise SourceCardIndexError(f"{name}: payment.billing_period of {card_id} is not an object")
    for key in ("start_month_offset", "end_month_offset"):
        if not _is_integer(period.get(key)):
            raise SourceCardIndexError(f"{name}: payment.billing_period.{key} of {card_id} is not an integer")

    if not _is_day(period.get("start_day")):
        raise SourceCardIndexError(f"{name}: payment.billing_period.start_day of {card_id} is not a day from 1 to 31")
    end_day = period.get("end_day")
    if end_day != "last" and not _is_day(end_day):
        raise SourceCardIndexError(
            f"{name}: payment.billing_period.end_day of {card_id} is not a day from 1 to 31 or \"last\""
        )
    if not FIRST_OFFSET <= period["start_month_offset"] <= period["end_month_offset"] <= LAST_OFFSET:
        raise SourceCardIndexError(
            f"{name}: payment.billing_period of {card_id} is not within {FIRST_OFFSET} to {LAST_OFFSET} months "
            "of the payment month, start first"
        )

    month = CONTINUITY_FROM
    for _ in range(CONTINUITY_MONTHS):
        start = billing_boundary(month, period["start_month_offset"], period["start_day"])
        end = billing_boundary(month, period["end_month_offset"], period["end_day"])
        following = add_months(month, 1)
        following_start = billing_boundary(following, period["start_month_offset"], period["start_day"])
        if end < start or following_start != end + timedelta(days=1):
            raise SourceCardIndexError(
                f"{name}: payment.billing_period of {card_id} leaves a day in no payment month or in two "
                f"(payment months {month_text(month)} and {month_text(following)})"
            )
        month = following


def _check_deposit_splits(name: str, card_id: str, splits: Any) -> None:


    if not isinstance(splits, list):
        raise SourceCardIndexError(f"{name}: payment.deposit_splits of {card_id} is not a list")
    for position, split in enumerate(splits):
        where = f"payment.deposit_splits[{position}]"
        if not isinstance(split, dict):
            raise SourceCardIndexError(f"{name}: {where} of {card_id} is not an object")
        for key in ("person", "label"):
            value = split.get(key)
            if not isinstance(value, str) or not value.strip():
                raise SourceCardIndexError(f"{name}: {where}.{key} of {card_id} is missing or blank")
        if not _is_ratio(split.get("ratio")):
            raise SourceCardIndexError(f"{name}: {where}.ratio of {card_id} is not a finite number of 0 or more")


def _is_ratio(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def _is_integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_day(value: Any) -> bool:
    return _is_integer(value) and 1 <= value <= 31


def _card(card_id: str, payment: Dict[str, Any], sources: List[str]) -> SourceCard:
    return SourceCard(
        card_id=card_id,
        label=payment["source_label"],
        display_name=payment["display_name"],
        sort_order=payment.get("sort_order", DEFAULT_SORT_ORDER),
        manual_entry_default=payment.get("manual_entry_default", False),
        sources=tuple(sorted(sources)),
        payment=dict(payment),
    )
