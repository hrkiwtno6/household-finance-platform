

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Iterable


RULE_VERSION = "nl_reconciliation_5"


NEAR_DAYS = 3


NEAR_LIMIT = 5


@dataclass(frozen=True)
class Line:

    ref: int
    usage_day: date
    signed_amount: int


@dataclass(frozen=True)
class Existing:

    ref: int
    usage_day: date
    signed_amount: int


@dataclass(frozen=True)
class ExactGroup:

    usage_day: date
    signed_amount: int
    lines: tuple[int, ...]
    existing: tuple[int, ...]
    keep: int
    create: int
    delete: int

    pairs: tuple[tuple[int, int], ...]
    needs_choice: bool


@dataclass(frozen=True)
class NearCandidate:

    line: int
    existing: int
    day_diff: int


@dataclass(frozen=True)
class Matching:
    groups: tuple[ExactGroup, ...]
    near: tuple[NearCandidate, ...]


    held_lines: frozenset[int]
    held_existing: frozenset[int]

    crowded_lines: frozenset[int]


def match(lines: Iterable[Line], existing: Iterable[Existing]) -> Matching:
    lines_by_key: dict[tuple[date, int], list[int]] = defaultdict(list)
    for line in lines:
        lines_by_key[(line.usage_day, line.signed_amount)].append(line.ref)
    existing_by_key: dict[tuple[date, int], list[int]] = defaultdict(list)
    for row in existing:
        existing_by_key[(row.usage_day, row.signed_amount)].append(row.ref)

    groups: list[ExactGroup] = []


    residual_lines: list[tuple[int, date, int]] = []


    residual_existing: dict[tuple[int, int], list[int]] = defaultdict(list)
    for key in sorted(set(lines_by_key) | set(existing_by_key)):
        line_refs = tuple(sorted(lines_by_key.get(key, ())))
        existing_refs = tuple(sorted(existing_by_key.get(key, ())))
        n, m = len(line_refs), len(existing_refs)
        one_to_one = n == 1 and m == 1
        groups.append(
            ExactGroup(
                usage_day=key[0],
                signed_amount=key[1],
                lines=line_refs,
                existing=existing_refs,
                keep=min(n, m),
                create=max(n - m, 0),
                delete=max(m - n, 0),
                pairs=((line_refs[0], existing_refs[0]),) if one_to_one else (),
                needs_choice=n >= 1 and m >= 1 and not one_to_one,
            )
        )
        if m == 0:
            residual_lines.extend((ref, key[0], key[1]) for ref in line_refs)
        if n == 0:
            residual_existing[(key[1], key[0].toordinal())].extend(existing_refs)


    day_diffs = [diff for diff in range(-NEAR_DAYS, NEAR_DAYS + 1) if diff]
    near: list[NearCandidate] = []
    crowded: set[int] = set()
    for line_ref, line_day, amount in residual_lines:
        ordinal = line_day.toordinal()
        buckets = [(diff, residual_existing.get((amount, ordinal + diff), ())) for diff in day_diffs]
        if sum(len(refs) for _, refs in buckets) > NEAR_LIMIT:
            crowded.add(line_ref)
            continue
        near.extend(
            NearCandidate(line=line_ref, existing=existing_ref, day_diff=diff)
            for diff, refs in buckets
            for existing_ref in refs
        )
    near.sort(key=lambda candidate: (candidate.line, candidate.existing))

    return Matching(
        groups=tuple(groups),
        near=tuple(near),
        held_lines=frozenset(candidate.line for candidate in near),
        held_existing=frozenset(candidate.existing for candidate in near),
        crowded_lines=frozenset(crowded),
    )
