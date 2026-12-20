from __future__ import annotations

from fastapi import APIRouter, Depends

from src.modules.ai_chat.ai_client import ChatConfigurationError, ChatProviderError
from src.modules.ai_chat.schemas import ChatRequest, ChatResponse
from src.modules.ai_chat.service import AiChatService
from src.presentation.server_errors import server_error
from src.security.dependencies import build_access_context
from src.security.models import AccessContext
from src.security.request_text import StorableTextRoute

router = APIRouter(route_class=StorableTextRoute, tags=["ai_chat"])

CHAT_NOT_CONFIGURED = "the chat provider is not configured"
CHAT_PROVIDER_FAILED = "the chat provider failed"


def get_ai_chat_service():
    return AiChatService()


@router.post("/ai/chat", response_model=ChatResponse)
def chat(
    payload: ChatRequest,
    _access: AccessContext = Depends(build_access_context),
    service: AiChatService = Depends(get_ai_chat_service),
):
    try:
        response_text, model = service.chat(payload.provider, payload.message)
        return ChatResponse(provider=payload.provider, model=model, response=response_text)
    except ChatConfigurationError as e:
        failure = server_error(e, operation="ai_chat.chat", status_code=503, detail=CHAT_NOT_CONFIGURED)
    except ChatProviderError as e:


        failure = server_error(e, operation="ai_chat.chat", status_code=502, detail=CHAT_PROVIDER_FAILED)
    except Exception as e:
        failure = server_error(e, operation="ai_chat.chat")
    raise failure from None
