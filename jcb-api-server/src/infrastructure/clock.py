

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo


SERVING_TIMEZONE = ZoneInfo("Asia/Tokyo")


def now() -> dt.datetime:
    return dt.datetime.now(SERVING_TIMEZONE)


def today() -> dt.date:
    return now().date()


def month_start(reference: dt.date | None = None) -> dt.date:
    return (reference or today()).replace(day=1)
