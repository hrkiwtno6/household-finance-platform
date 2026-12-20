from __future__ import annotations

try:
    from src.infrastructure.ai_chat import ChatConfigurationError, ChatProviderError, send_chat_message
except ModuleNotFoundError:
    class ChatConfigurationError(RuntimeError):
        pass

    class ChatProviderError(RuntimeError):
        pass

    def send_chat_message(provider: str, message: str):
        raise ChatConfigurationError("AI chat is currently unavailable")
