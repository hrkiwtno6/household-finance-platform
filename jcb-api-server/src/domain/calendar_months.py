

from __future__ import annotations

import re
from datetime import MAXYEAR, MINYEAR, date, timedelta

_MONTH_TEXT = re.compile(r"([0-9]{4})-(0[1-9]|1[0-2])", re.ASCII)


class OutsideCalendarError(ValueError):
    pass


def month_text(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def month_from_text(text: str) -> date | None:


    matched = _MONTH_TEXT.fullmatch(text)
    if matched is None:
        return None
    year = int(matched.group(1))
    if year < MINYEAR:
        return None
    return date(year, int(matched.group(2)), 1)


def shift_month(month: date, offset: int) -> date | None:
    index = month.year * 12 + month.month - 1 + offset
    year, zero_based_month = divmod(index, 12)
    if not MINYEAR <= year <= MAXYEAR:
        return None
    return date(year, zero_based_month + 1, 1)


def day_after(day: date) -> date | None:
    if day == date.max:
        return None
    return day + timedelta(days=1)
