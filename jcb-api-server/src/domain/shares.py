

from __future__ import annotations


class AdvanceRefusedError(LookupError, ValueError):
    pass


def equal_shares(total: int, people: int) -> list[int]:


    if people <= 0:
        return []
    base, remainder = divmod(total, people)
    return [base + (1 if index < remainder else 0) for index in range(people)]


def advance_shares(
    total: int, member_user_ids: list[str], payer_user_id: str
) -> list[tuple[str, int]]:


    if payer_user_id not in member_user_ids:
        raise AdvanceRefusedError(f"the payer {payer_user_id} is not a member of this household")


    ordered = [payer_user_id, *sorted(set(member_user_ids) - {payer_user_id})]
    return [
        (user_id, amount)
        for user_id, amount in zip(ordered, equal_shares(total, len(ordered)))
        if amount > 0
    ]


def advance_rows(
    total: int, member_user_ids: list[str], payer_user_id: str
) -> list[tuple[str, int]]:


    others = [
        (user_id, amount)
        for user_id, amount in advance_shares(total, member_user_ids, payer_user_id)
        if user_id != payer_user_id
    ]
    owed = sum(amount for _, amount in others)
    if owed == 0:
        return []
    return [(payer_user_id, -owed), *others]


def ratio_shares(total: int, ratios: list[tuple[str, int]]) -> dict[str, int]:


    shares = {user_id: total * ratio // 10000 for user_id, ratio in ratios}
    if shares:
        first = min(ratios, key=lambda item: (-item[1], item[0]))[0]
        shares[first] += total - sum(shares.values())
    return shares
