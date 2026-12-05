"""Authenticated AI assistant endpoints (thin router).

Session authentication, CSRF token validation, and Origin checks come from
``CurrentUser`` and middleware. All business rules, RBAC, conversation ownership,
and draft confirmation logic live in ``app.agents.service`` and existing ERP services.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path
from langchain_core.language_models.chat_models import BaseChatModel

from app.agents import service as assistant_service
from app.agents.extraction import ExtractorCallable
from app.api.deps import AppSettings, CurrentUser, DbSession
from app.api.routes.workflow import Time
from app.core.permissions import Permission
from app.integrations import mailbox
from app.schemas.assistant import (
    AssistantMessageOut,
    AssistantStatusOut,
    ConversationCreateInput,
    ConversationOut,
    DraftActionResult,
    DraftCancelInput,
    DraftConfirmInput,
    MessageInput,
)
from app.services import access, documents

router = APIRouter(prefix="/api/assistant", tags=["assistant"])

ConvId = Annotated[str, Path(min_length=4, max_length=64)]
EmailId = Annotated[str, Path(min_length=1, max_length=64)]


def get_assistant_llm() -> BaseChatModel | None:
    """Overridable FastAPI dependency for unit tests; defaults to real ChatOllama."""
    return None


def get_assistant_extractor() -> ExtractorCallable | None:
    """Overridable FastAPI dependency for unit tests; defaults to real Ollama JSON extractor."""
    return None


OptionalLlm = Annotated[BaseChatModel | None, Depends(get_assistant_llm)]
OptionalExtractor = Annotated[ExtractorCallable | None, Depends(get_assistant_extractor)]


@router.get("/status", response_model=AssistantStatusOut)
def assistant_status(
    user: CurrentUser,
    db: DbSession,
    settings: AppSettings,
) -> AssistantStatusOut:
    return assistant_service.get_status(db, user, settings=settings)


@router.get("/sample-emails", response_model=mailbox.SampleEmailListOut)
def list_sample_emails(
    user: CurrentUser,
    db: DbSession,
) -> mailbox.SampleEmailListOut:
    access.require(db, user, Permission.ASSISTANT_USE, resource="assistant.sample_emails")
    access.require(db, user, Permission.PR_CREATE, resource="assistant.sample_emails")
    return mailbox.list_sample_emails()


@router.get("/sample-emails/{email_id}", response_model=mailbox.SampleEmail)
def get_sample_email(
    email_id: EmailId,
    user: CurrentUser,
    db: DbSession,
) -> mailbox.SampleEmail:
    access.require(db, user, Permission.ASSISTANT_USE, resource="assistant.sample_emails")
    access.require(db, user, Permission.PR_CREATE, resource="assistant.sample_emails")
    return mailbox.get_sample_email(email_id)


@router.get("/documents", response_model=documents.DocumentListOut)
def list_policy_documents(
    user: CurrentUser,
    db: DbSession,
) -> documents.DocumentListOut:
    access.require(db, user, Permission.ASSISTANT_USE, resource="assistant.documents")
    return documents.list_documents(db, access.agent_context(user))


@router.post("/conversations", response_model=ConversationOut)
def create_conversation(
    _data: ConversationCreateInput,
    user: CurrentUser,
    db: DbSession,
    time: Time,
) -> ConversationOut:
    return assistant_service.start_conversation(db, user, time=time)


@router.get("/conversations/{conversation_id}", response_model=ConversationOut)
def read_conversation(
    conversation_id: ConvId,
    user: CurrentUser,
    db: DbSession,
    time: Time,
) -> ConversationOut:
    return assistant_service.get_conversation(db, user, conversation_id, time=time)


@router.post("/conversations/{conversation_id}/messages", response_model=AssistantMessageOut)
def post_message(
    conversation_id: ConvId,
    data: MessageInput,
    user: CurrentUser,
    db: DbSession,
    time: Time,
    settings: AppSettings,
    llm: OptionalLlm,
    extractor: OptionalExtractor,
) -> AssistantMessageOut:
    return assistant_service.send_message(
        db,
        user,
        conversation_id,
        data,
        time=time,
        settings=settings,
        llm=llm,
        extractor=extractor,
    )


@router.post("/conversations/{conversation_id}/confirm", response_model=DraftActionResult)
def confirm_purchase_draft(
    conversation_id: ConvId,
    data: DraftConfirmInput,
    user: CurrentUser,
    db: DbSession,
    time: Time,
    settings: AppSettings,
    llm: OptionalLlm,
) -> DraftActionResult:
    return assistant_service.confirm_draft(
        db,
        user,
        conversation_id,
        data,
        time=time,
        settings=settings,
        llm=llm,
    )


@router.post("/conversations/{conversation_id}/cancel", response_model=DraftActionResult)
def cancel_purchase_draft(
    conversation_id: ConvId,
    data: DraftCancelInput,
    user: CurrentUser,
    db: DbSession,
    time: Time,
    settings: AppSettings,
    llm: OptionalLlm,
) -> DraftActionResult:
    return assistant_service.cancel_draft(
        db,
        user,
        conversation_id,
        data,
        time=time,
        settings=settings,
        llm=llm,
    )
