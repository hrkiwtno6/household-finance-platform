

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Iterable, Mapping, Sequence

from src.modules.nl_reconciliation.statement_store import KEPT_BY_USER, LINE_BASES, SavedLink


SKIP_DELETED = "detail_deleted"
SKIP_OUT_OF_SCOPE = "detail_out_of_scope"


@dataclass(frozen=True)
class StatementLine:

    ref: int
    usage_day: date
    signed_amount: int
    merchant: str


@dataclass(frozen=True)
class Resolution:

    fixed: tuple[tuple[int, int, str], ...]

    skipped: tuple[tuple[int, str, int], ...]

    kept: frozenset[int]

    free_lines: tuple[int, ...]
    free_details: frozenset[int]


@dataclass(frozen=True)
class Phantom:


    detail_id: int
    usage_day: date
    signed_amount: int


def phantoms(
    links: Iterable[SavedLink],
    member_ids: Iterable[int],
    *,
    visible: Iterable[int],
    keys: Mapping[int, tuple[date, int]],
) -> tuple[Phantom, ...]:


    members = frozenset(int(detail_id) for detail_id in member_ids)
    visible = frozenset(int(detail_id) for detail_id in visible)
    found = {
        link.detail_id: Phantom(link.detail_id, *keys[link.detail_id])
        for link in links
        if link.detail_id not in visible and link.detail_id not in members
    }
    return tuple(found[detail_id] for detail_id in sorted(found))


def resolve(
    lines: Sequence[StatementLine],
    links: Iterable[SavedLink],
    member_ids: Iterable[int],
    *,
    visible: Iterable[int],
    deleted: Iterable[int],
) -> Resolution:


    members = frozenset(int(detail_id) for detail_id in member_ids)
    visible = frozenset(int(detail_id) for detail_id in visible)
    deleted = frozenset(int(detail_id) for detail_id in deleted)
    every_link = tuple(links)
    links = tuple(link for link in every_link if link.detail_id in visible)

    def reason(link: SavedLink) -> str:
        return SKIP_DELETED if link.detail_id in deleted else SKIP_OUT_OF_SCOPE

    def content_of(link: SavedLink) -> tuple[date, int, str]:
        return link.usage_day, link.signed_amount, link.merchant


    unseen_before: dict[tuple[date, int, str], list[int]] = defaultdict(list)
    for link in every_link:
        if link.detail_id not in visible and link.basis in LINE_BASES:
            unseen_before[content_of(link)].append(link.occurrence)

    def position(link: SavedLink) -> int:
        return link.occurrence - sum(
            1 for occurrence in unseen_before.get(content_of(link), ()) if occurrence < link.occurrence
        )


    by_content: dict[tuple[date, int, str], list[int]] = defaultdict(list)
    for line in sorted(lines, key=lambda item: item.ref):
        by_content[(line.usage_day, line.signed_amount, line.merchant)].append(line.ref)

    saved_by_content: dict[tuple[date, int, str], list[SavedLink]] = defaultdict(list)
    for link in links:
        if link.basis in LINE_BASES:
            saved_by_content[content_of(link)].append(link)

    fixed: list[tuple[int, int, str]] = []
    skipped: list[tuple[int, str, int]] = []
    for content, saved in saved_by_content.items():
        refs = by_content.get(content, [])
        saved = sorted(saved, key=position)
        if any(position(link) >= len(refs) for link in saved):


            gone = [link for link in saved if link.detail_id not in members]
            surplus = len(refs) - (len(saved) - len(gone))
            if surplus > 0:
                skipped += [
                    (ref, reason(link), link.detail_id) for ref, link in zip(refs[len(refs) - surplus:], gone)
                ]
            continue
        for link in saved:
            ref = refs[position(link)]
            if link.detail_id in members:
                fixed.append((ref, link.detail_id, link.basis))
            else:
                skipped.append((ref, reason(link), link.detail_id))

    taken_lines = {ref for ref, _, _ in fixed} | {ref for ref, _, _ in skipped}
    taken_details = {detail_id for _, detail_id, _ in fixed}
    return Resolution(
        fixed=tuple(sorted(fixed)),
        skipped=tuple(sorted(skipped)),
        kept=frozenset(
            link.detail_id for link in links if link.basis == KEPT_BY_USER and link.detail_id in members
        ),
        free_lines=tuple(line.ref for line in sorted(lines, key=lambda item: item.ref) if line.ref not in taken_lines),
        free_details=members - taken_details,
    )
