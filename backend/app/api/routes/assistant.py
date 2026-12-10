"""Protected endpoints for MediSync Intelligence Assistant."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.db.session import get_db
from app.models import User
from app.schemas.assistant import (
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantStatusResponse,
)
from app.services.assistant_service import get_assistant_status, process_assistant_chat
from app.services.llm_provider import BaseLLMProvider, get_llm_provider

router = APIRouter(prefix="/assistant", tags=["AI Assistant"])


@router.get("/status", response_model=AssistantStatusResponse)
def get_status(
    _: User = Depends(get_current_user),
    provider: BaseLLMProvider = Depends(get_llm_provider),
) -> AssistantStatusResponse:
    """Return safe readiness and configuration status for MediSync Intelligence Assistant."""
    return get_assistant_status(provider=provider)


@router.post("/chat", response_model=AssistantChatResponse)
def post_chat(
    payload: AssistantChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    provider: BaseLLMProvider = Depends(get_llm_provider),
) -> AssistantChatResponse:
    """Answer an operational supply-chain question grounded in verified MediSync backend data."""
    return process_assistant_chat(
        db=db,
        current_user=current_user,
        payload=payload,
        provider=provider,
    )
