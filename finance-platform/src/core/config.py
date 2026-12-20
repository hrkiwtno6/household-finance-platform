from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def load_structured_file(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        try:
            import yaml
        except ImportError as exc:
            raise RuntimeError(f"{path} is not JSON-compatible and PyYAML is not installed") from exc
        loaded = yaml.safe_load(text)
        return loaded or {}


def load_app_config(root: Path | None = None, environment: str = "dev") -> dict[str, Any]:
    root = root or project_root()
    config = load_structured_file(root / "configs" / "app.yaml")
    env_path = root / "configs" / "environments" / f"{environment}.yaml"
    if env_path.exists():
        config.update(load_structured_file(env_path))
    return _expand_env(config)


def load_source_definition(source: str, root: Path | None = None) -> dict[str, Any]:
    root = root or project_root()
    path = root / "metadata" / "source_definitions" / f"{source}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"source definition not found: {path}")
    return load_structured_file(path)


def load_mapping(name: str, root: Path | None = None) -> dict[str, Any]:
    root = root or project_root()
    return load_structured_file(root / "metadata" / "mappings" / f"{name}.yaml")


def _expand_env(value: Any) -> Any:
    if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
        return os.getenv(value[2:-1], value)
    if isinstance(value, dict):
        return {key: _expand_env(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_expand_env(item) for item in value]
    return value
