from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from src.security.models import (
    PARTNER_PERSONAL_DISABLED,
    GroupDisplaySettings,
)


@dataclass(frozen=True)
class PersonalLedgerGrant:


    viewer_user_id: str
    target_user_id: str
    status: str = PARTNER_PERSONAL_DISABLED
    requested_by: str | None = None
    approver_user_id: str | None = None
    requested_at: datetime | None = None
    decided_at: datetime | None = None


@dataclass(frozen=True)
class GroupMember:
    user_id: str
    display_name: str


@dataclass(frozen=True)
class GroupDisplayState:


    settings: GroupDisplaySettings
    viewer_user_id: str = ""
    members: tuple[GroupMember, ...] = ()
    grants: tuple[PersonalLedgerGrant, ...] = ()
    readable_personal_user_ids: frozenset[str] = field(default_factory=frozenset)

    def outgoing(self, target_user_id: str) -> PersonalLedgerGrant:


        for grant in self.grants:
            if grant.viewer_user_id == self.viewer_user_id and grant.target_user_id == target_user_id:
                return grant
        return PersonalLedgerGrant(
            viewer_user_id=self.viewer_user_id,
            target_user_id=target_user_id,
            status=PARTNER_PERSONAL_DISABLED,
        )

    def incoming(self, viewer_user_id: str) -> PersonalLedgerGrant:
        for grant in self.grants:
            if grant.viewer_user_id == viewer_user_id and grant.target_user_id == self.viewer_user_id:
                return grant
        return PersonalLedgerGrant(
            viewer_user_id=viewer_user_id,
            target_user_id=self.viewer_user_id,
            status=PARTNER_PERSONAL_DISABLED,
        )


class GroupDisplaySettingsNotFoundError(LookupError):
    pass


class PostgresGroupDisplaySettingsRepository:
    def __init__(self, conn):
        self.conn = conn

    def load(self, *, group_id: str, current_user_id: str) -> GroupDisplayState:


        cursor = self.conn.cursor()
        cursor.execute(
            """
            SELECT g.show_shared,
                   m.user_id, m.display_name,
                   grant_row.viewer_user_id, grant_row.target_user_id, grant_row.status,
                   grant_row.requested_by, grant_row.approver_user_id,
                   grant_row.requested_at, grant_row.decided_at
            FROM groups AS g
            LEFT JOIN users AS m
                   ON m.group_id = g.group_id
                  AND m.active = TRUE
                  AND m.user_id <> %s
            LEFT JOIN group_personal_ledger_grants AS grant_row
                   ON grant_row.group_id = g.group_id
                  AND (
                        (grant_row.viewer_user_id = %s AND grant_row.target_user_id = m.user_id)
                     OR (grant_row.target_user_id = %s AND grant_row.viewer_user_id = m.user_id)
                  )
            WHERE g.group_id = %s
            ORDER BY m.id, grant_row.viewer_user_id
            """,
            (current_user_id, current_user_id, current_user_id, group_id),
        )
        rows = cursor.fetchall()
        if not rows:
            raise GroupDisplaySettingsNotFoundError(f"Group {group_id} has no display settings row")

        settings = GroupDisplaySettings(show_shared=bool(rows[0][0]))
        members: list[GroupMember] = []
        grants: list[PersonalLedgerGrant] = []
        seen_members: set[str] = set()
        for row in rows:
            member_id = row[1]


            if member_id is not None and member_id not in seen_members:
                seen_members.add(member_id)
                members.append(GroupMember(user_id=str(member_id), display_name=str(row[2])))
            if row[3] is not None:
                grants.append(
                    PersonalLedgerGrant(
                        viewer_user_id=str(row[3]),
                        target_user_id=str(row[4]),
                        status=str(row[5]),
                        requested_by=row[6],
                        approver_user_id=row[7],
                        requested_at=row[8],
                        decided_at=row[9],
                    )
                )


        readable = frozenset(member.user_id for member in members)
        return GroupDisplayState(
            settings=settings,
            viewer_user_id=current_user_id,
            members=tuple(members),
            grants=tuple(grants),
            readable_personal_user_ids=readable,
        )

    def set_show_shared(self, *, group_id: str, show_shared: bool) -> None:
        cursor = self.conn.cursor()
        cursor.execute(
            """
            UPDATE groups
            SET show_shared = %s,
                updated_at = CURRENT_TIMESTAMP
            WHERE group_id = %s
            """,
            (show_shared, group_id),
        )
        if cursor.rowcount == 0:
            raise GroupDisplaySettingsNotFoundError(f"Group {group_id} has no display settings row")
        self.conn.commit()

    def transition_personal_ledger_grant(
        self,
        *,
        group_id: str,
        viewer_user_id: str,
        target_user_id: str,
        from_status: str,
        to_status: str,
        requested_by: str | None = None,
        approver_user_id: str | None = None,
        actor_must_be_approver: str | None = None,
        actor_must_be_requester: str | None = None,
        actor_must_be_a_party: str | None = None,
        record_request_time: bool = False,
        record_decision_time: bool = False,
    ) -> bool:


        cursor = self.conn.cursor()
        conditions = [
            "group_id = %s",
            "viewer_user_id = %s",
            "target_user_id = %s",
            "status = %s",
        ]
        params: list = [to_status, requested_by, approver_user_id, group_id, viewer_user_id, target_user_id, from_status]
        if actor_must_be_approver is not None:
            conditions.append("approver_user_id = %s")
            params.append(actor_must_be_approver)
        if actor_must_be_requester is not None:
            conditions.append("requested_by = %s")
            params.append(actor_must_be_requester)
        if actor_must_be_a_party is not None:


            conditions.append("(viewer_user_id = %s OR target_user_id = %s)")
            params.extend([actor_must_be_a_party, actor_must_be_a_party])
        assignments = [
            "status = %s",
            "requested_by = %s",
            "approver_user_id = %s",
        ]
        if record_request_time:
            assignments.append("requested_at = CURRENT_TIMESTAMP")
            assignments.append("decided_at = NULL")
        if record_decision_time:
            assignments.append("decided_at = CURRENT_TIMESTAMP")
        assignments.append("updated_at = CURRENT_TIMESTAMP")

        if from_status == PARTNER_PERSONAL_DISABLED:


            cursor.execute(
                f"""
                INSERT INTO group_personal_ledger_grants
                    (group_id, viewer_user_id, target_user_id, status,
                     requested_by, approver_user_id,
                     requested_at, decided_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s,
                        {"CURRENT_TIMESTAMP" if record_request_time else "NULL"},
                        {"CURRENT_TIMESTAMP" if record_decision_time else "NULL"},
                        CURRENT_TIMESTAMP)
                ON CONFLICT (group_id, viewer_user_id, target_user_id) DO UPDATE
                   SET {", ".join(assignments)}
                 WHERE group_personal_ledger_grants.status = %s
                """,
                (
                    group_id,
                    viewer_user_id,
                    target_user_id,
                    to_status,
                    requested_by,
                    approver_user_id,
                    to_status,
                    requested_by,
                    approver_user_id,
                    from_status,
                ),
            )
        else:
            cursor.execute(
                f"""
                UPDATE group_personal_ledger_grants
                SET {", ".join(assignments)}
                WHERE {" AND ".join(conditions)}
                """,
                params,
            )
        changed = cursor.rowcount > 0
        if changed:
            self.conn.commit()
        else:
            self.conn.rollback()
        return changed
