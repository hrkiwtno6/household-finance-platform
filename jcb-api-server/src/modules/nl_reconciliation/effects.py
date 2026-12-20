

from __future__ import annotations

from dataclasses import dataclass

from src.modules.nl_reconciliation.failure import ApplicationFailedError
from src.modules.nl_reconciliation.statement_store import KEPT_BY_USER, KEPT_DEPENDENT

CHANGED_MERCHANT = "merchant"
CHANGED_SCOPE = "scope"


MARK_AS_STATEMENT = "none"
MARK_BY_PERSON = "person"


@dataclass(frozen=True)
class Creation:

    line: int
    scope: str


@dataclass(frozen=True)
class Adoption:


    line: int
    detail_id: int
    merchant: str | None
    scope: str | None
    mark: str | None
    protected: bool
    day_diff: int


@dataclass(frozen=True)
class Reservation:

    line: int
    detail_id: int
    day_diff: int


@dataclass(frozen=True)
class Deletion:

    detail_id: int


@dataclass(frozen=True)
class Keeping:


    detail_id: int
    basis: str


@dataclass(frozen=True)
class Effects:
    creations: tuple[Creation, ...]
    adoptions: tuple[Adoption, ...]
    reservations: tuple[Reservation, ...]
    deletions: tuple[Deletion, ...]
    keepings: tuple[Keeping, ...]

    skipped_lines: tuple[int, ...]

    @property
    def counts(self) -> dict[str, int]:
        return {
            "created": len(self.creations),
            "updated": sum(1 for item in self.adoptions if item.merchant is not None or item.scope is not None),
            "unchanged": sum(1 for item in self.adoptions if item.merchant is None and item.scope is None),
            "deleted": len(self.deletions),
        }

    @property
    def exceptions(self) -> dict[str, int]:
        return {
            "updates_declined": len(self.reservations),
            "deletes_kept": sum(1 for item in self.keepings if item.basis == KEPT_BY_USER),
            "deletes_withheld": sum(1 for item in self.keepings if item.basis == KEPT_DEPENDENT),
            "merchants_kept": sum(1 for item in self.adoptions if item.protected),
            "lines_skipped": len(self.skipped_lines),
        }


def effects_of(view: dict) -> Effects:


    if any(group["status"] != "resolved" for group in view["groups"]) or view["held_lines"]:
        raise ApplicationFailedError("undecided_plan")


    day_diffs = {
        (int(candidate["line"]), int(candidate["detail_id"])): int(candidate["day_diff"])
        for candidate in view["near_candidates"]
        if candidate["decision"] == "same"
    }


    statement_merchant = {
        int(line["line"]): line["merchant"] for group in view["groups"] for line in group["lines"]
    }

    creations: list[Creation] = []
    adoptions: list[Adoption] = []
    reservations: list[Reservation] = []
    deletions: list[Deletion] = []
    keepings: list[Keeping] = []
    for group in view["groups"]:
        for operation in group["operations"]:
            kind = operation["kind"]
            if kind == "create":
                creations.append(Creation(line=int(operation["line"]), scope=operation["after"]["scope"]))
            elif kind == "delete":
                detail_id = int(operation["detail_id"])
                if operation["included"]:
                    deletions.append(Deletion(detail_id=detail_id))
                else:
                    keepings.append(
                        Keeping(detail_id=detail_id, basis=KEPT_DEPENDENT if operation["withheld"] else KEPT_BY_USER)
                    )
            else:
                line, detail_id = int(operation["line"]), int(operation["detail_id"])
                day_diff = day_diffs.get((line, detail_id), 0)
                if not operation["included"]:
                    reservations.append(Reservation(line=line, detail_id=detail_id, day_diff=day_diff))
                    continue
                changes = set(operation["changes"])
                protected = CHANGED_MERCHANT in operation["protected"]
                if protected:
                    mark = None
                elif operation["after"]["merchant"] == statement_merchant[line]:
                    mark = MARK_AS_STATEMENT
                else:
                    mark = MARK_BY_PERSON
                adoptions.append(
                    Adoption(
                        line=line,
                        detail_id=detail_id,
                        merchant=operation["after"]["merchant"] if CHANGED_MERCHANT in changes else None,
                        scope=operation["after"]["scope"] if CHANGED_SCOPE in changes else None,
                        mark=mark,
                        protected=protected,
                        day_diff=day_diff,
                    )
                )

    return Effects(
        creations=tuple(sorted(creations, key=lambda item: item.line)),
        adoptions=tuple(sorted(adoptions, key=lambda item: item.detail_id)),
        reservations=tuple(sorted(reservations, key=lambda item: item.detail_id)),
        deletions=tuple(sorted(deletions, key=lambda item: item.detail_id)),
        keepings=tuple(sorted(keepings, key=lambda item: item.detail_id)),
        skipped_lines=tuple(sorted(int(line["line"]) for line in view["skipped_lines"])),
    )
