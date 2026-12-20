from __future__ import annotations

import logging
from calendar import monthrange
from dataclasses import dataclass
from datetime import MAXYEAR, MINYEAR, date, datetime, timedelta, timezone

from src.domain.calendar_months import OutsideCalendarError, day_after, month_from_text, month_text
from src.domain.shares import equal_shares as _equal_shares
from src.domain.shares import ratio_shares
from src.infrastructure import clock
from src.modules.payment_flow.card_index import SourceCardIndex, billing_boundary
from src.modules.payment_flow.repository import (
    BillingWindow,
    PostgresPaymentScheduleRepository,
    payment_card_configs,
)
from src.modules.payment_flow.service import PaymentFlowService
from src.security.models import AccessContext


MAX_HISTORY_MONTHS = 120

logger = logging.getLogger(__name__)


class PaymentScheduleDataError(RuntimeError):
    pass


class PaymentRequestError(Exception):
    pass


@dataclass(frozen=True)
class PaymentWindow:


    sources: list[str]
    start_date: date
    end_date_exclusive: date
    personal_user_ids: list[str]
    group_id: str
    include_shared: bool


def settles(transaction) -> bool:


    payer = getattr(transaction, "advance_payer_user_id", None)
    if (
        payer is not None
        and payer == getattr(transaction, "personal_user_id", None)
        and (getattr(transaction, "amount", None) or 0) > 0
    ):
        return False
    override = getattr(transaction, "settlement_override", None)
    if override in ("include", "exclude"):
        return override == "include"
    return getattr(transaction, "settlement_status", None) != "unreconciled"


class PaymentScheduleService:
    def __init__(self, conn, *, card_index: SourceCardIndex):
        self._repository = PostgresPaymentScheduleRepository(conn)
        self._card_index = card_index


        self._conn = conn

    def get_schedule(self, *, from_month: date, to_month: date, access: AccessContext) -> dict:
        if access.group_id is None:
            raise PaymentScheduleDataError("Authenticated user has no group")
        months = _month_range(from_month, to_month)
        if len(months) > 3:
            raise PaymentRequestError("payment schedule range must not exceed 3 months")

        members = self._repository.list_active_group_members(group_id=access.group_id)
        participants = _validate_participants(members, access)

        active_card_ids = self._repository.list_active_group_card_ids(group_id=access.group_id)
        configs = [
            config
            for config in payment_card_configs(self._card_index)
            if str(config.get("card_id")) in active_card_ids
        ]
        windows = _build_windows(months, configs)


        person_user_ids = _person_user_ids(access)
        aggregate_rows = self._repository.aggregate_payment_windows(
            windows,
            personal_user_ids=list(person_user_ids.values()),
            shared_group_id=access.group_id,
            include_shared=access.display.show_shared,
            viewer_user_id=access.user_id,
        )
        totals = {
            (row["payment_id"], row["scope"], row.get("owner_user_id")): row
            for row in aggregate_rows
        }
        statuses = {
            item["payment_id"]: item["status"]
            for item in PaymentFlowService(card_index=self._card_index, conn=self._conn).get_statuses(
                access.group_id
            )
        }
        today = clock.today()
        rents = self._rent_properties(access.group_id)
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "participants": participants,
            "months": [
                {
                    "month": month_text(payment_month),
                    "payments": [
                        *(
                            _build_payment_item(
                                payment_month, config, totals, statuses, today, person_user_ids,
                                _household_user_ids(participants),
                            )
                            for config in configs
                        ),
                        *_rent_items(payment_month, rents, statuses, today),
                    ],
                }
                for payment_month in months
            ],
        }

    def get_history(self, *, access: AccessContext, today: date | None = None) -> dict:


        if access.group_id is None:
            raise PaymentScheduleDataError("Authenticated user has no group")

        members = self._repository.list_active_group_members(group_id=access.group_id)
        participants = _validate_participants(members, access)

        active_card_ids = self._repository.list_active_group_card_ids(group_id=access.group_id)
        configs = [
            config
            for config in payment_card_configs(self._card_index)
            if str(config.get("card_id")) in active_card_ids
        ]

        today = today or clock.today()


        last_month = _add_months(today.replace(day=1), 1)
        earliest_usage = self._repository.earliest_settled_usage_date(
            personal_user_id=access.user_id,
            shared_group_id=access.group_id,
            include_shared=access.display.show_shared,
        )
        first_month = earliest_usage.replace(day=1) if earliest_usage else last_month
        if first_month > last_month:
            first_month = last_month
        months = _month_range(first_month, last_month)[-MAX_HISTORY_MONTHS:]

        windows = _build_windows(months, configs)


        person_user_ids = _person_user_ids(access)
        totals = {
            (row["payment_id"], row["scope"], row.get("owner_user_id")): row
            for row in self._repository.aggregate_payment_windows(
                windows,
                personal_user_ids=list(person_user_ids.values()),
                shared_group_id=access.group_id,
                include_shared=access.display.show_shared,
                viewer_user_id=access.user_id,
            )
        }
        statuses = {
            item["payment_id"]: item["status"]
            for item in PaymentFlowService(card_index=self._card_index, conn=self._conn).get_statuses(
                access.group_id
            )
        }

        rents = self._rent_properties(access.group_id)
        history_months = []
        for payment_month in months:
            payments = [
                item
                for item in (
                    _build_payment_item(
                        payment_month, config, totals, statuses, today, person_user_ids,
                        _household_user_ids(participants)
                    )
                    for config in configs
                )


                if item["transaction_count"] > 0 or item["withdrawal_date"] >= today.isoformat()
            ]


            payments.extend(_rent_items(payment_month, rents, statuses, today))
            if payments:
                history_months.append({"month": month_text(payment_month), "payments": payments})

        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "participants": participants,
            "months": history_months,
        }

    def _rent_properties(self, group_id: str) -> list[dict]:


        usable = []
        for prop in self._repository.list_group_rent_properties(group_id=group_id):
            shares = prop["shares"]
            if (
                not shares
                or not all(share["is_member"] for share in shares)
                or sum(int(share["ratio_bp"]) for share in shares) != 10000
            ):
                logger.warning(
                    "rent property %s of group %s is left out: its shares are not the group's members at 100%%",
                    prop["property_id"], group_id,
                )
                continue
            usable.append(prop)
        return usable

    def resolve_payment_window(self, *, payment_id: str, access: AccessContext) -> PaymentWindow:
        if access.group_id is None:
            raise PaymentScheduleDataError("Authenticated user has no group")
        if payment_id.startswith("rent:"):


            raise PaymentRequestError("a rent payment has no card transactions")
        card_id, separator, month_value = payment_id.rpartition(":")
        payment_month = month_from_text(month_value) if separator and card_id else None
        if payment_month is None:
            raise PaymentRequestError("payment_id must be CARD_ID:YYYY-MM")

        active_card_ids = self._repository.list_active_group_card_ids(group_id=access.group_id)
        if card_id not in active_card_ids:
            raise PaymentScheduleDataError("Payment card is not active for authenticated user's group")
        configs = [
            config
            for config in payment_card_configs(self._card_index)
            if str(config.get("card_id")) == card_id
        ]
        if len(configs) != 1:
            raise PaymentScheduleDataError(
                f"Expected exactly 1 payment config for {card_id}, got {len(configs)}"
            )
        config = configs[0]
        start_date, end_date_exclusive = billing_range(payment_month, config)
        sources = [str(source) for source in config["source_labels"]]
        personal_user_ids = list(_person_user_ids(access).values())
        return PaymentWindow(
            sources=sources,
            start_date=start_date,
            end_date_exclusive=end_date_exclusive,
            personal_user_ids=personal_user_ids,
            group_id=access.group_id,
            include_shared=access.display.show_shared,
        )

def _household_user_ids(participants: dict) -> list[dict]:


    return [participants["me"], *participants["others"]]


def _person_user_ids(access: AccessContext) -> dict[str, str]:


    people = {access.user_id: access.user_id}
    for user_id in sorted(access.readable_personal_user_ids):
        people[user_id] = user_id
    return people


def _validate_participants(members: list[dict], access: AccessContext) -> dict:


    if not members:
        raise PaymentScheduleDataError(f"No active group members for {access.group_id}")
    if any(member["group_id"] != access.group_id for member in members):
        raise PaymentScheduleDataError("Group member query returned a different group")
    current = [member for member in members if member["user_id"] == access.user_id]
    if len(current) != 1:
        raise PaymentScheduleDataError("Authenticated user is not unique in group members")
    others = [member for member in members if member["user_id"] != access.user_id]
    if len({member["user_id"] for member in others}) != len(others):
        raise PaymentScheduleDataError("Group members are not unique")
    return {
        "me": current[0],
        "others": others,
    }


def _month_range(from_month: date, to_month: date) -> list[date]:
    start = from_month.replace(day=1)
    end = to_month.replace(day=1)
    if start > end:
        raise PaymentRequestError("from must be before or equal to to")


    count = (end.year - start.year) * 12 + end.month - start.month + 1
    return [_add_months(start, offset) for offset in range(count)]


def _build_windows(months: list[date], configs: list[dict]) -> list[BillingWindow]:
    windows: list[BillingWindow] = []
    for payment_month in months:
        for config in configs:
            start_date, end_date_exclusive = billing_range(payment_month, config)
            for source in config["source_labels"]:
                windows.append(
                    BillingWindow(
                        payment_id=f'{config["card_id"]}:{month_text(payment_month)}',
                        card_id=str(config["card_id"]),
                        source=str(source),
                        start_date=start_date,
                        end_date_exclusive=end_date_exclusive,
                    )
                )
    return windows


def billing_range(payment_month: date, config: dict) -> tuple[date, date]:


    period = config["billing_period"]
    start = billing_boundary(payment_month, period["start_month_offset"], period["start_day"])
    inclusive_end = billing_boundary(payment_month, period["end_month_offset"], period["end_day"])
    following = day_after(inclusive_end)
    if following is None:


        raise OutsideCalendarError("the billing period ends on the last day of the calendar")
    return start, following


def _build_payment_item(payment_month, config, totals, statuses, today, person_user_ids, household):
    empty = {"total_amount": 0, "transaction_count": 0}
    payment_id = f'{config["card_id"]}:{month_text(payment_month)}'
    shared = totals.get((payment_id, "shared", None), empty)


    readable = set(person_user_ids.values())
    personal_by_person = {
        member["user_id"]: (
            totals.get((payment_id, "personal", member["user_id"]), empty)
            if member["user_id"] in readable
            else empty
        )
        for member in household
    }


    advance_by_person = {
        member["user_id"]: totals.get((payment_id, "advance", member["user_id"]), empty)
        for member in household
    }
    shared_total = int(shared["total_amount"])
    personal_total = sum(int(row["total_amount"]) for row in personal_by_person.values())
    advance_total = sum(int(row["total_amount"]) for row in advance_by_person.values())
    required_total = shared_total + personal_total + advance_total
    transaction_count = (
        int(shared["transaction_count"])
        + sum(int(row["transaction_count"]) for row in personal_by_person.values())
        + sum(int(row["transaction_count"]) for row in advance_by_person.values())
    )
    status = statuses.get(payment_id, "unpaid")
    withdrawal_date = _adjust_weekend(
        payment_month.replace(day=min(int(config["withdrawal_day"]), monthrange(payment_month.year, payment_month.month)[1]))
    )
    if status == "paid":
        schedule_status = "completed"
    elif transaction_count == 0:


        schedule_status = "unconfirmed"
    elif withdrawal_date < today:
        schedule_status = "overdue"
    elif (withdrawal_date - today).days <= 30:
        schedule_status = "soon"
    else:
        schedule_status = "upcoming"


    shares = _equal_shares(shared_total, len(household))
    deposit_instructions = []
    for member, shared_amount in zip(household, shares):
        user_id = member["user_id"]
        personal_amount = int(personal_by_person[user_id]["total_amount"])
        advance_amount = int(advance_by_person[user_id]["total_amount"])
        required_amount = shared_amount + personal_amount + advance_amount


        if required_amount == 0:
            continue
        deposit_instructions.append(
            {
                "person": user_id,
                "label": str(member.get("display_name") or user_id),
                "shared_amount": shared_amount,
                "personal_amount": personal_amount,
                "advance_amount": advance_amount,
                "required_amount": required_amount,
            }
        )
    return {
        "payment_id": payment_id,
        "kind": "card",
        "rent": None,
        "card_id": str(config["card_id"]),
        "card_name": str(config["display_name"]),
        "withdrawal_date": withdrawal_date.isoformat(),
        "account_name": str(config["withdrawal_bank_name"]),
        "account_alias": str(config["withdrawal_bank_alias"]),
        "shared_total": shared_total,
        "personal_total": personal_total,
        "required_total": required_total,
        "transaction_count": transaction_count,
        "status": status,
        "schedule_status": schedule_status,
        "deposit_instructions": deposit_instructions,
    }


def _rent_items(payment_month: date, rents: list[dict], statuses: dict, today: date) -> list[dict]:


    items = []
    for prop in rents:
        if payment_month < prop["start_month"]:
            continue
        payment_id = f'rent:{prop["property_id"]}:{month_text(payment_month)}'
        last_day = monthrange(payment_month.year, payment_month.month)[1]
        due_date = _adjust_weekend(payment_month.replace(day=min(int(prop["due_day"]), last_day)))
        status = statuses.get(payment_id, "unpaid")
        if status == "paid":
            schedule_status = "completed"
        elif due_date < today:
            schedule_status = "overdue"
        elif (due_date - today).days <= 30:
            schedule_status = "soon"
        else:
            schedule_status = "upcoming"
        rent_amount = int(prop["rent_amount"])
        amounts = ratio_shares(rent_amount, [(share["user_id"], int(share["ratio_bp"])) for share in prop["shares"]])
        items.append(
            {
                "payment_id": payment_id,
                "kind": "rent",
                "card_id": f'rent:{prop["property_id"]}',
                "card_name": f'家賃（{prop["property_name"]}）',
                "withdrawal_date": due_date.isoformat(),
                "account_name": str(prop["transfer_account_name"]),
                "account_alias": str(prop["transfer_account_name"]),
                "shared_total": rent_amount,
                "personal_total": 0,
                "required_total": rent_amount,
                "transaction_count": 0,
                "status": status,
                "schedule_status": schedule_status,
                "deposit_instructions": [
                    {
                        "person": share["user_id"],
                        "label": str(share.get("display_name") or share["user_id"]),
                        "shared_amount": amounts[share["user_id"]],
                        "personal_amount": 0,
                        "advance_amount": 0,
                        "required_amount": amounts[share["user_id"]],
                    }
                    for share in prop["shares"]
                ],
                "rent": {
                    "property_id": prop["property_id"],
                    "property_name": prop["property_name"],
                    "rent_amount": rent_amount,
                    "shares": [
                        {
                            "user_id": share["user_id"],
                            "ratio_bp": int(share["ratio_bp"]),
                            "amount": amounts[share["user_id"]],
                        }
                        for share in prop["shares"]
                    ],
                },
            }
        )
    return items


def _adjust_weekend(value: date) -> date:
    while value.weekday() >= 5:
        value += timedelta(days=1)
    return value


def _add_months(value: date, months: int) -> date:
    month_index = value.year * 12 + value.month - 1 + months
    year, zero_based_month = divmod(month_index, 12)
    if not MINYEAR <= year <= MAXYEAR:
        raise OutsideCalendarError("the month is off the calendar")
    return date(year, zero_based_month + 1, 1)
