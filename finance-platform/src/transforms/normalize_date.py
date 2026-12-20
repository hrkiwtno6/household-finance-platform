from __future__ import annotations

from datetime import datetime


DATE_FORMATS = (
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
    "%Y.%m.%d %H:%M",
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y.%m.%d",
    "%m/%d/%Y",
)


def normalize_date(value: str) -> datetime:
    normalized = value.strip()
    for date_format in DATE_FORMATS:
        try:
            parsed = datetime.strptime(normalized, date_format)
            if "%H" not in date_format:
                return parsed.replace(hour=0, minute=0, second=0, microsecond=0)
            return parsed
        except ValueError:
            continue
    raise ValueError(f"unsupported date: {value}")
