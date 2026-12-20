from __future__ import annotations

from contextlib import contextmanager

from src.domain.refusals import Refusal
from src.infrastructure.postgres import postgres_autocommit_connection, postgres_connection
from src.modules.group_display_settings.repository import (
    GroupDisplayState,
    GroupDisplaySettingsNotFoundError,
    PostgresGroupDisplaySettingsRepository,
)
from src.security.models import (
    PARTNER_PERSONAL_DISABLED,
    PARTNER_PERSONAL_ENABLED,
    PARTNER_PERSONAL_PENDING,
    AccessContext,
)


UNKNOWN_ACTION = "Unknown action"
DISPLAY_SETTING_FORBIDDEN = "Not allowed to change this display setting"


class DisplaySettingsForbiddenError(PermissionError):
    pass


class UnknownGrantActionError(Exception):
    pass


REQUEST = "request"
APPROVE = "approve"
REJECT = "reject"
CANCEL = "cancel"
DISABLE = "disable"
PARTNER_PERSONAL_ACTIONS = (REQUEST, APPROVE, REJECT, CANCEL, DISABLE)


class GroupDisplaySettingsService:


    def __init__(
        self,
        *,
        connection_factory=postgres_connection,
        read_connection_factory=postgres_autocommit_connection,
        repository_factory=PostgresGroupDisplaySettingsRepository,
    ):
        self._connection_factory = connection_factory


        self._read_connection_factory = read_connection_factory
        self._repository_factory = repository_factory

    def load_state(self, *, group_id: str, current_user_id: str) -> GroupDisplayState:
        with self._read_repository_context() as repository:
            return repository.load(group_id=group_id, current_user_id=current_user_id)

    def describe(self, access: AccessContext) -> dict:
        return self._present(self._state(access), access)

    def set_show_shared(self, access: AccessContext, show_shared: bool) -> dict:
        group_id = self._require_group(access)
        with self._repository_context() as repository:
            repository.set_show_shared(group_id=group_id, show_shared=show_shared)
            return self._present(repository.load(group_id=group_id, current_user_id=access.user_id), access)

    def act_on_personal_ledger_grant(self, access: AccessContext, target_user_id: str, action: str) -> dict:


        group_id = self._require_group(access)
        if action not in PARTNER_PERSONAL_ACTIONS:
            raise UnknownGrantActionError(UNKNOWN_ACTION)
        with self._repository_context() as repository:
            state = repository.load(group_id=group_id, current_user_id=access.user_id)
            member_ids = {member.user_id for member in state.members}
            if target_user_id not in member_ids:


                raise DisplaySettingsForbiddenError("That member is not in this household")

            if action == REQUEST:
                grant = state.outgoing(target_user_id)
                if grant.status != PARTNER_PERSONAL_DISABLED:
                    raise Refusal("display_settings_changed")
                changed = repository.transition_personal_ledger_grant(
                    group_id=group_id,
                    viewer_user_id=access.user_id,
                    target_user_id=target_user_id,
                    from_status=PARTNER_PERSONAL_DISABLED,
                    to_status=PARTNER_PERSONAL_PENDING,
                    requested_by=access.user_id,
                    approver_user_id=target_user_id,
                    record_request_time=True,
                )
            elif action in (APPROVE, REJECT):


                grant = state.incoming(target_user_id)
                if grant.status != PARTNER_PERSONAL_PENDING:


                    if state.outgoing(target_user_id).status == PARTNER_PERSONAL_PENDING:
                        raise DisplaySettingsForbiddenError(
                            "Only the member who was asked can answer the request"
                        )
                    raise Refusal("display_settings_changed")


                if grant.approver_user_id != access.user_id:
                    raise DisplaySettingsForbiddenError("Only the member who was asked can answer the request")
                changed = repository.transition_personal_ledger_grant(
                    group_id=group_id,
                    viewer_user_id=target_user_id,
                    target_user_id=access.user_id,
                    from_status=PARTNER_PERSONAL_PENDING,
                    to_status=PARTNER_PERSONAL_ENABLED if action == APPROVE else PARTNER_PERSONAL_DISABLED,
                    actor_must_be_approver=access.user_id,
                    record_decision_time=True,
                )
            elif action == CANCEL:
                grant = state.outgoing(target_user_id)
                if grant.status != PARTNER_PERSONAL_PENDING:


                    if state.incoming(target_user_id).status == PARTNER_PERSONAL_PENDING:
                        raise DisplaySettingsForbiddenError(
                            "Only the member who asked can withdraw the request"
                        )
                    raise Refusal("display_settings_changed")
                if grant.requested_by != access.user_id:
                    raise DisplaySettingsForbiddenError("Only the member who asked can withdraw the request")
                changed = repository.transition_personal_ledger_grant(
                    group_id=group_id,
                    viewer_user_id=access.user_id,
                    target_user_id=target_user_id,
                    from_status=PARTNER_PERSONAL_PENDING,
                    to_status=PARTNER_PERSONAL_DISABLED,
                    actor_must_be_requester=access.user_id,
                    record_decision_time=True,
                )
            else:


                outgoing = state.outgoing(target_user_id)
                incoming = state.incoming(target_user_id)
                if outgoing.status == PARTNER_PERSONAL_ENABLED:
                    viewer, target = access.user_id, target_user_id
                elif incoming.status == PARTNER_PERSONAL_ENABLED:
                    viewer, target = target_user_id, access.user_id
                else:
                    raise Refusal("display_settings_changed")
                changed = repository.transition_personal_ledger_grant(
                    group_id=group_id,
                    viewer_user_id=viewer,
                    target_user_id=target,
                    from_status=PARTNER_PERSONAL_ENABLED,
                    to_status=PARTNER_PERSONAL_DISABLED,
                    actor_must_be_a_party=access.user_id,
                    record_decision_time=True,
                )

            if not changed:

                raise Refusal("display_settings_changed")
            return self._present(repository.load(group_id=group_id, current_user_id=access.user_id), access)

    def _state(self, access: AccessContext) -> GroupDisplayState:
        return self.load_state(group_id=self._require_group(access), current_user_id=access.user_id)

    @staticmethod
    def _require_group(access: AccessContext) -> str:
        if not access.group_id:
            raise GroupDisplaySettingsNotFoundError("Authenticated user has no group")
        return access.group_id

    @staticmethod
    def _present(state: GroupDisplayState, access: AccessContext) -> dict:


        members = []
        for member in state.members:
            outgoing = state.outgoing(member.user_id)
            incoming = state.incoming(member.user_id)
            actions: list[str] = []
            if outgoing.status == PARTNER_PERSONAL_DISABLED:
                actions.append(REQUEST)
            if outgoing.status == PARTNER_PERSONAL_PENDING and outgoing.requested_by == access.user_id:
                actions.append(CANCEL)
            if incoming.status == PARTNER_PERSONAL_PENDING and incoming.approver_user_id == access.user_id:
                actions.extend([APPROVE, REJECT])
            if PARTNER_PERSONAL_ENABLED in (outgoing.status, incoming.status):
                actions.append(DISABLE)
            members.append(
                {
                    "user_id": member.user_id,
                    "display_name": member.display_name,


                    "outgoing_status": outgoing.status,
                    "incoming_status": incoming.status,
                    "requested_by": outgoing.requested_by or incoming.requested_by,
                    "approver_user_id": outgoing.approver_user_id or incoming.approver_user_id,
                    "requested_at": outgoing.requested_at or incoming.requested_at,
                    "decided_at": outgoing.decided_at or incoming.decided_at,


                    "available_actions": actions,
                }
            )
        return {
            "show_shared": state.settings.show_shared,
            "self_user_id": state.viewer_user_id,
            "members": members,
        }

    @contextmanager
    def _repository_context(self):
        with self._connection_factory() as conn:
            yield self._repository_factory(conn)

    @contextmanager
    def _read_repository_context(self):
        with self._read_connection_factory() as conn:
            yield self._repository_factory(conn)
