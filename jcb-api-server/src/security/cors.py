from __future__ import annotations

import os
from urllib.parse import urlparse


def allowed_cors_origins() -> list[str]:
    configured = os.getenv("CORS_ALLOWED_ORIGINS")


    environment = os.getenv("APP_ENV", "").strip().lower()
    if configured is None:
        return ["http://localhost:4200", "http://127.0.0.1:4200"] if environment == "development" else []

    origins = [origin.strip().rstrip("/") for origin in configured.split(",") if origin.strip()]
    for origin in origins:
        parsed = urlparse(origin)
        if origin == "*" or parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.path:
            raise RuntimeError("CORS_ALLOWED_ORIGINS must contain explicit HTTP(S) origins")
    return list(dict.fromkeys(origins))
