

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.config import load_structured_file


JST = timezone(timedelta(hours=9))

BODY_FIELDS = ("package", "notification_key", "posted_at", "title", "text", "big_text")


class AppNotificationDefinitionError(ValueError):
    pass


def app_notification_sources(root: Path) -> dict[str, dict]:


    definitions = Path(root) / "metadata" / "source_definitions"
    found: dict[str, dict] = {}
    for path in sorted(definitions.glob("*.yaml")):
        definition = load_structured_file(path)
        spec = definition.get("app_notification")
        if not spec:
            continue
        source = definition.get("source") or path.stem
        pattern = spec.get("accept_pattern")
        if not isinstance(pattern, str) or not pattern:
            raise AppNotificationDefinitionError(f"{source} declares app notices without an accept_pattern")
        try:
            re.compile(pattern)
        except re.error as exc:
            raise AppNotificationDefinitionError(f"{source}'s accept_pattern does not compile") from exc
        card_id = (definition.get("payment") or {}).get("card_id")
        for package in spec.get("packages") or []:
            if package in found:
                raise AppNotificationDefinitionError(
                    f"{package} is claimed by both {found[package]['source']} and {source}"
                )
            found[package] = {"source": source, "accept_pattern": pattern, "card_id": card_id}
    return found


def accepts_notice(accept_pattern: str, *, title: str | None, text: str | None, big_text: str | None) -> bool:
    return any(
        re.search(accept_pattern, value) for value in (title, text, big_text) if value
    )


def notice_body(
    *,
    package: str,
    notification_key: str,
    posted_at_ms: int,
    title: str | None,
    text: str | None,
    big_text: str | None,
) -> bytes:
    posted_at = datetime.fromtimestamp(posted_at_ms / 1000, tz=JST).strftime("%Y/%m/%d %H:%M")
    values = {
        "package": package,
        "notification_key": notification_key,
        "posted_at": posted_at,
        "title": title,
        "text": text,
        "big_text": big_text,
    }
    lines = [f"{field}: {_folded(values[field])}" for field in BODY_FIELDS if values[field]]
    return ("\n".join(lines) + "\n").encode("utf-8")


_LINE_BREAK = re.compile(r"\r\n|\r|\n")


def _folded(value: str) -> str:


    return _LINE_BREAK.sub("\n  ", value)
