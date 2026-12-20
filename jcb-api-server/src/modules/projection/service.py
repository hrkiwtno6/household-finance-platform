from __future__ import annotations

from datetime import date, datetime


def owned_row(row: dict, *, user_id: str, group_id: str) -> dict:


    if not user_id or not group_id:
        raise ValueError("a row needs both a user and a group")
    return {
        **row,
        "personal_user_id": user_id,
        "group_id": group_id,
    }


def project_messages(
    finance_platform, message_ids, *, owner_user_id: str | None = None, owner_group_id: str | None = None,
) -> list[dict]:


    if (owner_user_id is None) != (owner_group_id is None):
        raise ValueError("owner_user_id and owner_group_id go together")
    if not message_ids:
        return []
    owner = {}
    if owner_user_id is not None:
        owner = {"owner_user_id": owner_user_id, "group_id": owner_group_id}
    return finance_platform.project_dashboard_transactions_by_message_ids(sorted(set(message_ids)), **owner)


class ProjectionSyncService:


    def __init__(
        self,
        repository,
        finance_platform,
        *,
        paid_months,
        owner_user_id: str | None = None,
        owner_group_id: str | None = None,
    ):
        if (owner_user_id is None) != (owner_group_id is None):
            raise ValueError("owner_user_id and owner_group_id go together")
        self._repository = repository
        self._finance_platform = finance_platform
        self._paid_months = paid_months
        self._owner_user_id = owner_user_id
        self._owner_group_id = owner_group_id

    def _owned(self, rows: list[dict]) -> list[dict]:
        if self._owner_user_id is None:
            return rows
        return [owned_row(row, user_id=self._owner_user_id, group_id=self._owner_group_id) for row in rows]

    def sync_by_message_ids(self, message_ids) -> int:


        if not message_ids:
            return 0
        return self.sync_projected(project_messages(
            self._finance_platform, message_ids,
            owner_user_id=self._owner_user_id, owner_group_id=self._owner_group_id,
        ))

    def sync_projected(self, rows: list[dict]) -> int:
        return self._repository.sync_projection_rows(self._owned(rows), paid_months=self._paid_months)


class EmptyBillingWindowError(ValueError):
    pass


class UncoveredBillingWindowError(ValueError):
    pass


PRELIMINARY = "preliminary"


def _usage_date(row: dict) -> date:
    return datetime.fromisoformat(str(row["occurred_at"])).date()


class UnsafeWindowSyncError(RuntimeError):
    pass


NO_SUCCESSOR = "sorted, and no row in the projection takes it over"
AMBIGUOUS_PAIRING = "sorted, and paired by order or distance among equal charges sorted differently"
SUCCESSOR_NOT_SYNCED = "sorted, and the statement row taking it over is outside this window and not synced yet"


WANTED_ROW_DELETED = "in the projection, and logically deleted in the table; this sync restores nothing"
SUCCESSOR_DELETED = "removed by this plan, and the statement row taking it over is logically deleted"


def _sorting(state: dict[str, dict | None], transaction_id: str | None) -> tuple | None:
    row = state.get(transaction_id) if transaction_id else None
    if not row or not row["is_edited"]:
        return None


    return (row["scope"], row["category"])


def _is_deleted(state: dict[str, dict | None], transaction_id: str | None) -> bool:
    row = state.get(transaction_id) if transaction_id else None
    return bool(row and row.get("deleted"))


def _deleted_blocks(
    rows: list[dict],
    obsolete: list[dict],
    projection_by_id: dict[str, dict],
    state: dict[str, dict | None],
) -> dict[str, str]:
    blocked = {
        row["transaction_id"]: WANTED_ROW_DELETED
        for row in rows
        if _is_deleted(state, row["transaction_id"])
    }
    successors = _successors(projection_by_id)
    for row in obsolete:
        successor = successors.get(row["transaction_id"])
        if successor and _is_deleted(state, successor["transaction_id"]):
            blocked.setdefault(row["transaction_id"], SUCCESSOR_DELETED)
    return blocked


def _successors(projection_by_id: dict[str, dict]) -> dict[str, dict]:
    return {
        row["notice_transaction_id"]: row
        for row in projection_by_id.values()
        if row.get("notice_transaction_id")
    }


def _pairing_rows(row: dict, projection_by_id: dict[str, dict]) -> list[dict | None]:
    return [
        projection_by_id.get(transaction_id)
        for transaction_id in row.get("pairing_row_ids") or [row["transaction_id"]]
    ]


def _pairing_notice_ids(row: dict, projection_by_id: dict[str, dict]) -> set[str]:
    notice_ids = set(row.get("pairing_notice_ids") or [row["notice_transaction_id"]])
    for rival in _pairing_rows(row, projection_by_id):
        if rival:
            notice_ids.update(rival.get("pairing_notice_ids") or [])
    return notice_ids


def _pairing_is_safe(row: dict, projection_by_id: dict[str, dict], state: dict[str, dict | None]) -> bool:


    rivals = _pairing_rows(row, projection_by_id)
    notice_ids = _pairing_notice_ids(row, projection_by_id)
    if len(rivals) == 1 and len(notice_ids) == 1:
        return True
    if any(rival is None or not rival.get("notice_transaction_id") for rival in rivals):
        return False
    return len({_sorting(state, notice_id) for notice_id in notice_ids}) == 1


def _involved_transaction_ids(rows: list[dict], obsolete: list[dict], projection_by_id: dict[str, dict]) -> set[str]:
    involved = {row["transaction_id"] for row in rows} | {row["transaction_id"] for row in obsolete}
    for row in rows:
        if row.get("notice_transaction_id"):
            involved.update(_pairing_notice_ids(row, projection_by_id))
            involved.update(row.get("pairing_row_ids") or [])
    successors = _successors(projection_by_id)
    for row in obsolete:
        successor = successors.get(row["transaction_id"])
        if successor:
            involved.add(successor["transaction_id"])
    return involved


def _plan_sortings(
    rows: list[dict],
    obsolete: list[dict],
    projection_by_id: dict[str, dict],
    state: dict[str, dict | None],
) -> tuple[list[dict], list[dict]]:


    window_ids = {row["transaction_id"] for row in rows}
    successors = _successors(projection_by_id)
    carries: list[dict] = []
    blocked: dict[str, str] = {}
    for row in rows:
        notice_id = row.get("notice_transaction_id")
        if _sorting(state, notice_id) is None:
            continue
        if not _pairing_is_safe(row, projection_by_id, state):
            blocked[notice_id] = AMBIGUOUS_PAIRING
            continue
        if _sorting(state, row["transaction_id"]) is None:
            carries.append({"from": notice_id, "to": row["transaction_id"]})
    for row in obsolete:
        transaction_id = row["transaction_id"]
        if transaction_id in blocked or _sorting(state, transaction_id) is None:
            continue
        successor = successors.get(transaction_id)
        if successor is None:
            blocked[transaction_id] = NO_SUCCESSOR
        elif successor["transaction_id"] not in window_ids and _sorting(state, successor["transaction_id"]) is None:
            blocked[transaction_id] = SUCCESSOR_NOT_SYNCED
    return carries, [
        {"transaction_id": transaction_id, "reason": reason, **state[transaction_id]}
        for transaction_id, reason in blocked.items()
    ]


class BillingWindowSync:


    def __init__(self, repository, finance_platform, *, paid_months):
        self._repository = repository
        self._finance_platform = finance_platform


        self._paid_months = paid_months

    def plan(
        self,
        *,
        sources: list[str],
        start_date: date,
        end_date_exclusive: date,
        owner_user_id: str,
        owner_group_id: str,
        account_id: str,
    ) -> dict:
        if not owner_user_id or not owner_group_id:
            raise ValueError("the window's owner needs both a user and a group")
        if not account_id:
            raise ValueError("the window belongs to one card, so it needs an account")


        projection = self._finance_platform.project_dashboard_transactions_for_account(
            owner_user_id=owner_user_id, group_id=owner_group_id, account_id=account_id,
        )
        wanted = [
            row
            for row in projection
            if row.get("source") in set(sources)
            and start_date <= _usage_date(row) < end_date_exclusive
        ]
        if not wanted:


            raise EmptyBillingWindowError(
                f"the projection holds no {'/'.join(sorted(sources))} row between "
                f"{start_date} and {end_date_exclusive}"
            )
        uncovered = [row for row in wanted if row.get("settlement_status") == PRELIMINARY]
        if uncovered:


            raise UncoveredBillingWindowError(
                f"{len(uncovered)} row(s) between {start_date} and {end_date_exclusive} are still "
                f"preliminary, so no confirmed statement covers this window. Without one this "
                f"plan cannot tell a charge the statement left out from a charge it has not "
                f"reached yet. Nothing takes a statement into the rows this plan reads any more "
                f"(#373), so a window that was not covered before then stays refused"
            )

        owned = [owned_row(row, user_id=owner_user_id, group_id=owner_group_id) for row in wanted]
        wanted_ids = {row["transaction_id"] for row in wanted}
        existing = self._repository.list_window_rows(
            sources=sources,
            start_date=start_date,
            end_date_exclusive=end_date_exclusive,
        )
        missing = [row for row in existing if row["transaction_id"] not in wanted_ids]


        canonical_owners = self._finance_platform.canonical_owners_for_transactions(
            [row["transaction_id"] for row in missing]
        )
        obsolete = [
            row for row in missing
            if canonical_owners.get(row["transaction_id"]) == owner_user_id
        ]


        intruders = sorted(
            row["transaction_id"]
            for row in missing
            if row["transaction_id"] in canonical_owners
            and (
                (row.get("personal_user_id") and row["personal_user_id"] != owner_user_id)
                or canonical_owners[row["transaction_id"]] != owner_user_id
            )
        )
        if intruders:
            raise UnsafeWindowSyncError(
                f"{len(intruders)} row(s) in this window belong to another person, and this plan "
                f"reads only {owner_user_id}'s card; removing them would delete rows no statement "
                f"was consulted about: {', '.join(intruders)}"
            )
        projection_by_id = {row["transaction_id"]: row for row in projection}
        state = self._repository.load_edit_state(_involved_transaction_ids(owned, obsolete, projection_by_id))
        carries, blocked = _plan_sortings(owned, obsolete, projection_by_id, state)
        already = {row["transaction_id"] for row in blocked}
        blocked += [
            {"transaction_id": transaction_id, "reason": reason, **state[transaction_id]}
            for transaction_id, reason in _deleted_blocks(owned, obsolete, projection_by_id, state).items()
            if transaction_id not in already
        ]


        self._repository.refuse_paid_window(
            owned,
            [row["transaction_id"] for row in obsolete],
            carries=[(carry["from"], carry["to"]) for carry in carries],
            paid_months=self._paid_months,
        )
        kept = [row for row in owned if _sorting(state, row["transaction_id"]) is not None]


        settling = [row for row in owned if row.get("settlement_status") != "unreconciled"]
        return {
            "rows": owned,
            "obsolete": obsolete,
            "edit_state": state,
            "carries": carries,
            "blocked": blocked,
            "kept_count": len(kept),
            "existing_count": len(existing),
            "existing_amount": sum(int(row["amount"]) for row in existing),
            "upsert_count": len(owned),
            "upsert_amount": sum(int(row["amount"]) for row in owned),
            "delete_count": len(obsolete),
            "delete_amount": sum(int(row["amount"]) for row in obsolete),
            "settling_count": len(settling),
            "settling_amount": sum(int(row["amount"]) for row in settling),
        }

    def execute(self, plan: dict) -> dict:
        if plan["blocked"]:
            raise UnsafeWindowSyncError(
                f"{len(plan['blocked'])} row(s) have nowhere certain to go; nothing was written"
            )
        synced, deleted = self._repository.sync_window_rows(
            plan["rows"],
            [row["transaction_id"] for row in plan["obsolete"]],
            paid_months=self._paid_months,
            carries=[(carry["from"], carry["to"]) for carry in plan["carries"]],
            expected_state=plan["edit_state"],
        )
        return {
            "synced_count": synced,
            "deleted_count": deleted,
            "carried_count": len(plan["carries"]),
            "kept_count": plan["kept_count"],
        }
