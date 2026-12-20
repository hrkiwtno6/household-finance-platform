from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import requests

LINE_PUSH_ENDPOINT = "https://api.line.me/v2/bot/message/push"


class LineNotificationError(Exception):
    pass


def capture_dashboard_screenshot(
    *,
    dashboard_dir: Path,
    dashboard_url: str,
    output_path: Path,
    timeout_ms: int = 30000,
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "npx",
        "playwright",
        "screenshot",
        "--full-page",
        f"--timeout={timeout_ms}",
        dashboard_url,
        str(output_path),
    ]
    result = subprocess.run(command, cwd=dashboard_dir, capture_output=True, text=True)
    if result.returncode != 0:
        raise LineNotificationError(
            "failed to capture dashboard screenshot: "
            f"stdout={result.stdout.strip()} stderr={result.stderr.strip()}"
        )
    if not output_path.exists():
        raise LineNotificationError(f"screenshot file was not created: {output_path}")
    return output_path


def build_screenshot_url(public_base_url: str, image_path: Path) -> str:
    base = public_base_url.rstrip("/")
    if not base.startswith("https://"):
        raise LineNotificationError("LINE_SCREENSHOT_PUBLIC_BASE_URL must start with https://")
    return f"{base}/{image_path.name}"


def push_line_screenshot(
    *,
    channel_access_token: str,
    to: str,
    text: str,
    image_url: str,
) -> dict[str, Any]:
    payload = {
        "to": to,
        "messages": [
            {
                "type": "text",
                "text": text,
            },
            {
                "type": "image",
                "originalContentUrl": image_url,
                "previewImageUrl": image_url,
            },
        ],
    }
    response = requests.post(
        LINE_PUSH_ENDPOINT,
        headers={
            "Authorization": f"Bearer {channel_access_token}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=30,
    )
    if response.ok:
        return {"status_code": response.status_code, "request_id": response.headers.get("x-line-request-id")}
    try:
        detail = response.json()
    except ValueError:
        detail = response.text
    raise LineNotificationError(f"LINE push failed: {response.status_code} {detail}")
