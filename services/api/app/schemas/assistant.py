"""Pydantic schemas for the M4 governed AI assistant API and confirmed drafts."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import Ref
from app.schemas.workflow import (
    Command,
    DuplicateMatch,
    Issue,
    MaterialAvailability,
    PlannedStage,
    PurchaseRequestResult,
)

CapabilityGroup = Literal["business_intelligence", "procurement", "operations"]
DraftStatus = Literal["pending_confirmation", "confirmed", "cancelled", "expired", "stale"]


class ConversationCreateInput(Command):
    title: Annotated[str | None, Field(max_length=120)] = None


class MessageInput(Command):
    message: Annotated[str, Field(min_length=1, max_length=4000)]
    sample_email_id: Annotated[str | None, Field(min_length=1, max_length=64)] = None


class DraftConfirmInput(Command):
    draft_id: Annotated[str, Field(min_length=8, max_length=80)]


class DraftCancelInput(Command):
    draft_id: Annotated[str, Field(min_length=8, max_length=80)]
    reason: Annotated[str | None, Field(max_length=300)] = None


class RecordRef(BaseModel):
    entity_type: str
    entity_id: str
    label: str
    href: str | None = None


class PolicyRef(BaseModel):
    doc_id: str
    title: str
    heading: str | None = None
    classification: str
    excerpt: str
    source_label: str


class ExecutionEvent(BaseModel):
    step: int
    kind: Literal["intent", "tool_call", "validation", "interrupt", "submission", "refusal", "error"]
    capability_group: CapabilityGroup | None = None
    tool_name: str | None = None
    label: str
    status: Literal["ok", "denied", "error", "awaiting_confirmation"]
    duration_ms: int | None = None


class ToolResultBlock(BaseModel):
    tool_name: str
    capability_group: CapabilityGroup
    title: str
    status: Literal["ok", "denied", "error"]
    summary: str
    data: dict[str, Any]
    record_refs: list[RecordRef] = Field(default_factory=list)
    disclosures: list[str] = Field(default_factory=list)
    integration_label: str | None = None


class PurchaseRequestDraftOut(BaseModel):
    draft_id: str
    conversation_id: str
    status: DraftStatus
    created_at: datetime
    expires_at: datetime
    source_channel: Literal["chat", "email"]
    material: Ref
    vendor: Ref
    vendor_source: str | None = None
    quantity: Decimal
    unit: str
    priority: Literal["Low", "Normal", "High", "Urgent"]
    notes: str | None = None
    unit_cost_aed: Decimal | None = None
    total_value_aed: Decimal | None = None
    availability: MaterialAvailability | None = None
    approval_stages: list[PlannedStage] = Field(default_factory=list)
    would_be_blocked: bool = False
    warnings: list[Issue] = Field(default_factory=list)
    issues: list[Issue] = Field(default_factory=list)
    duplicate: DuplicateMatch | None = None
    can_confirm: bool = False
    disclosures: list[str] = Field(default_factory=list)
    submitted_pr_id: str | None = None
    submitted_status: str | None = None


class AssistantMessageOut(BaseModel):
    message_id: str
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    capability_groups: list[CapabilityGroup] = Field(default_factory=list)
    execution_events: list[ExecutionEvent] = Field(default_factory=list)
    tool_results: list[ToolResultBlock] = Field(default_factory=list)
    record_refs: list[RecordRef] = Field(default_factory=list)
    policy_refs: list[PolicyRef] = Field(default_factory=list)
    draft: PurchaseRequestDraftOut | None = None
    clarification_needed: bool = False
    permission_denied: bool = False
    grounding_corrected: bool = False
    model_used: str | None = None
    latency_ms: int | None = None


class ConversationOut(BaseModel):
    conversation_id: str
    created_at: datetime
    updated_at: datetime
    messages: list[AssistantMessageOut]
    active_draft: PurchaseRequestDraftOut | None = None
    available_capabilities: list[CapabilityGroup]
    persistence_notice: str


class DraftActionResult(BaseModel):
    conversation_id: str
    draft: PurchaseRequestDraftOut
    purchase_request: PurchaseRequestResult | None = None
    assistant_message: AssistantMessageOut
    stale_replacement_draft: PurchaseRequestDraftOut | None = None


class ToolSpecOut(BaseModel):
    name: str
    capability_group: CapabilityGroup
    description: str
    access_mode: Literal["read"]
    required_permissions: list[str]
    business_service: str


class AssistantStatusOut(BaseModel):
    ollama_reachable: bool
    model: str
    model_installed: bool | None
    available_tools: list[ToolSpecOut]
    available_capabilities: list[CapabilityGroup]
    integration_labels: dict[str, str]
    persistence_notice: str
