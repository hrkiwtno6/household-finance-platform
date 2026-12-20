from __future__ import annotations

from src.modules.ai_chat.ai_client import ChatConfigurationError, ChatProviderError, send_chat_message


class AiChatService:
    def chat(self, provider: str, message: str) -> tuple[str, str]:
        return send_chat_message(provider, message)
