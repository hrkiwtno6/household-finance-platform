from __future__ import annotations

from dataclasses import dataclass, field


PARTNER_PERSONAL_DISABLED = "disabled"
PARTNER_PERSONAL_PENDING = "pending"
PARTNER_PERSONAL_ENABLED = "enabled"
PARTNER_PERSONAL_STATUSES = (
    PARTNER_PERSONAL_DISABLED,
    PARTNER_PERSONAL_PENDING,
    PARTNER_PERSONAL_ENABLED,
)


@dataclass(frozen=True)
class AuthenticatedUser:

    user_id: str
    email: str
    google_sub: str | None
    group_id: str | None
    display_name: str

    @classmethod
    def from_row(cls, row: dict) -> "AuthenticatedUser":
        return cls(
            user_id=row["user_id"],
            email=row["email"],
            google_sub=row.get("google_sub"),
            group_id=row.get("group_id"),
            display_name=row["display_name"],
        )


@dataclass(frozen=True)
class GroupDisplaySettings:


    show_shared: bool = False


PARTNER_ROWS_NOT_VISIBLE = "Partner rows are not shared with you"


class PartnerRowsNotVisibleError(PermissionError):


    def __init__(self, detail: str = PARTNER_ROWS_NOT_VISIBLE) -> None:
        super().__init__(detail)
        self.detail = detail


@dataclass(frozen=True)
class AccessContext:
    user_id: str
    group_id: str | None
    email: str
    display_name: str


    display: GroupDisplaySettings = field(default_factory=GroupDisplaySettings)


    readable_personal_user_ids: frozenset[str] = frozenset()

    def to_scope(self) -> "AccessScope":
        return AccessScope(
            personal_user_id=self.user_id,
            shared_group_id=self.group_id,
            include_shared=self.display.show_shared,
        )

    def may_read_personal(self, target_user_id: str) -> bool:
        return target_user_id in self.readable_personal_user_ids

    def to_partner_scope(self, target_user_id: str) -> "AccessScope":


        if not self.may_read_personal(target_user_id):
            raise PartnerRowsNotVisibleError()
        return AccessScope(
            personal_user_id=target_user_id,
            shared_group_id=self.group_id,
            include_shared=False,
        )


@dataclass(frozen=True)
class AccessScope:
    personal_user_id: str
    shared_group_id: str | None


    include_shared: bool

    def as_kwargs(self) -> dict[str, str | bool | None]:
        return {
            "personal_user_id": self.personal_user_id,
            "shared_group_id": self.shared_group_id,
            "include_shared": self.include_shared,
        }
