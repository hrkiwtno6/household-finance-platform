

from __future__ import annotations

import base64
import json
import os
import random
import time
import urllib.error
import urllib.request

MODEL = os.getenv("RECEIPT_OCR_MODEL", "gemini-3.8-flash")


PROMPT_VERSION = "receipt-v2"
HOST = "https://generativelanguage.googleapis.com/v1beta"

def schema_for(choices: dict[str, str]) -> dict:


    return {
        "type": "object",
        "properties": {
            "occurred_at": {"type": "string", "description": "YYYY-MM-DD。読めなければ空文字"},
            "merchant_name": {"type": "string"},
            "total_amount": {"type": "integer", "description": "支払総額（円、税込）"},
            "line_items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "amount": {"type": "integer"},
                        "category": {"type": "string", "enum": sorted(choices)},
                    },
                    "required": ["name", "amount", "category"],
                },
            },
        },
        "required": ["occurred_at", "merchant_name", "total_amount", "line_items"],
    }


def prompt_for(choices: dict[str, str]) -> str:


    listing = "\n".join(f"- {key}: {description}" for key, description in sorted(choices.items()))
    return f"""このレシート画像を読み取って JSON で返してください。

- occurred_at はレシートに印字された購入日（YYYY-MM-DD）。年が省略されていれば画像の他の情報から推測し、それも無ければ空文字
- total_amount は実際に支払った総額（税込、値引き後）。円単位の整数
- line_items は商品行。金額は各行の税込金額。小計・税・合計・釣銭の行は含めない
- 読み取れない項目は空文字か 0 にする。推測で埋めない

商品行それぞれに家計簿の費目を1つ付けてください。選べるのは次のキーだけです。

{listing}

**何を買ったか（商品名）を第一の根拠にしてください。店名は補助にすぎません。**
店名が示す業態と商品の中身が食い違うときは、商品の中身を採ってください。
（例：書店で文具を買えば文具、スポーツ店で服を買えば服、パン屋でパンを買えば食料品）
商品名からも決まらない場合だけ uncategorized を選んでください。
"""


class ReceiptReadingError(RuntimeError):
    pass


class GeminiReceiptReader:
    model = MODEL
    prompt_version = PROMPT_VERSION

    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "")
        if not self.api_key:
            raise ReceiptReadingError("GEMINI_API_KEY is not configured")

    def read(self, *, content: bytes, content_type: str, choices: dict) -> dict:
        body = json.dumps({
            "contents": [{"parts": [
                {"text": prompt_for(choices)},
                {"inline_data": {"mime_type": content_type,
                                 "data": base64.b64encode(content).decode()}},
            ]}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
                "responseSchema": schema_for(choices),
            },
        }).encode()
        request = urllib.request.Request(
            f"{HOST}/models/{self.model}:generateContent?key={self.api_key}",
            data=body, headers={"Content-Type": "application/json"})
        payload = self._post(request)
        try:
            text = payload["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text)
        except (KeyError, IndexError, ValueError) as exc:
            raise ReceiptReadingError(f"読み取り結果を解釈できない: {exc}") from exc

    @staticmethod
    def _post(request, attempts: int = 4) -> dict:


        delay = 2.0
        for attempt in range(1, attempts + 1):
            try:
                with urllib.request.urlopen(request, timeout=120) as response:
                    return json.load(response)
            except urllib.error.HTTPError as exc:
                if exc.code not in (429, 503) or attempt == attempts:
                    raise ReceiptReadingError(f"読み取りが失敗した: HTTP {exc.code}") from exc
                exc.read()
                time.sleep(delay + random.uniform(0, 1))
                delay = min(delay * 2, 30)
        raise ReceiptReadingError("unreachable")
