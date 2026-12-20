from __future__ import annotations

import re
from pathlib import Path


JCB_USAGE_DATETIME_PREFIX = "jcb_usage_datetime_yyyymmddhhmm"
_JCB_USAGE_DATETIME_RE = re.compile(
    r"【ご利用日時.*?】\s*(\d{4})/(\d{2})/(\d{2})\s+(\d{2}):(\d{2})"
)
_PREFIXED_STEM_RE = re.compile(r"^(?P<prefix>\d{12})_(?P<rest>.+)$")


def preserved_filename(source_definition: dict, input_path: Path) -> str:
    options = source_definition.get("options", {})
    filename = input_path.name
    strategy = options.get("filename_prefix_strategy")
    prefix = _filename_prefix(strategy, input_path, options.get("encoding", "utf-8"))
    if not prefix or filename.startswith(f"{prefix}_"):
        return filename
    return f"{prefix}_{filename}"


def logical_stem(path: Path, source_definition: dict) -> str:
    stem = path.stem
    strategy = source_definition.get("options", {}).get("filename_prefix_strategy")
    if strategy == JCB_USAGE_DATETIME_PREFIX:
        match = _PREFIXED_STEM_RE.match(stem)
        if match:
            return match.group("rest")
    return stem


def _filename_prefix(strategy: str | None, input_path: Path, encoding: str) -> str | None:
    if strategy != JCB_USAGE_DATETIME_PREFIX:
        return None
    text = input_path.read_text(encoding=encoding)
    match = _JCB_USAGE_DATETIME_RE.search(text)
    if not match:
        return None
    year, month, day, hour, minute = match.groups()
    return f"{year}{month}{day}{hour}{minute}"
