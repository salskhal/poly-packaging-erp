"""Request and result models of the state-changing business commands.

Request models forbid unknown fields: a client cannot supply a requester,
approver, role, actor type, price, value or threshold.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.common import Ref

Identifier = Annotated[str, Field(min_length=1, max_length=40)]
# Bounded so an absurd exponent is a validation error; business limits are in the services.
Quantity = Annotated[Decimal, Field(allow_inf_nan=False, ge=Decimal("-1e40"), le=Decimal("1e40"),
                                    max_digits=50, decimal_places=12)]


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @model_validator(mode="after")
    def _no_nul(self):  # type: ignore[no-untyped-def]
        if any(isinstance(v, str) and "\x00" in v for v in self.__dict__.values()):
            raise ValueError("text must not contain NUL characters")
        return self


class PurchaseRequestInput(Command):
    material_id: Identifier
    vendor_id: Identifier
    quantity: Quantity
    unit: Annotated[str, Field(min_length=1, max_length=16)]
    priority: Literal["Low", "Normal", "High", "Urgent"] = "Normal"
    notes: Annotated[str | None, Field(max_length=1000)] = None


class CancelInput(Command):
    reason: Annotated[str, Field(min_length=3, max_length=500)]
    expected_version: Annotated[int, Field(ge=1)]


class DecisionInput(Command):
    decision: Literal["approve", "reject"]
    comment: Annotated[str | None, Field(max_length=500)] = None
    expected_version: Annotated[int, Field(
        ge=1, description="Version of the purchase request the approver looked at")]


class ReceiptInput(Command):
    quantity: Quantity
    unit: Annotated[str, Field(min_length=1, max_length=16)]
    inventory_id: Identifier
    notes: Annotated[str | None, Field(max_length=500)] = None


class HoldReviewInput(Command):
    decision: Literal["authorise_release", "keep_on_hold"]
    reason: Annotated[str, Field(min_length=10, max_length=500)]
    hold_token: Annotated[str, Field(min_length=8, max_length=64,
                                     description="The hold state shown to the reviewer")]


class ReleaseInput(Command):
    hold_token: Annotated[str, Field(min_length=8, max_length=64)]


class Issue(BaseModel):
    code: str
    message: str


class PlannedStage(BaseModel):
    sequence: int
    approval_level: str
    approver: Ref | None
    status: str
    blocked_reason: str | None = None


class DuplicateMatch(BaseModel):
    pr_id: str
    basis: Literal["open_request", "within_24_hours"]


class MaterialAvailability(BaseModel):
    unit: str
    on_hand_quantity: Decimal
    reorder_level: Decimal
    coverage_status: str
    explanation: str


class PurchaseRequestPreview(BaseModel):
    """A non-committing evaluation. Nothing is stored; submission revalidates."""

    can_submit: bool
    issues: list[Issue]
    warnings: list[Issue]
    material: Ref | None
    vendor: Ref | None
    quantity: Decimal
    unit: str
    unit_cost_aed: Decimal | None
    total_value_aed: Decimal | None
    approval_stages: list[PlannedStage]
    would_be_blocked: bool
    duplicate: DuplicateMatch | None
    availability: MaterialAvailability | None


class PurchaseRequestResult(BaseModel):
    pr_id: str
    status: str
    status_reason: str | None
    version: int
    quantity: Decimal
    unit: str
    unit_cost_aed: Decimal | None
    total_value_aed: Decimal | None
    approval_stages: list[PlannedStage]


class DecisionResult(BaseModel):
    pr_id: str
    step_id: int
    decision: Literal["approve", "reject"]
    pr_status: str
    pr_version: int
    next_approver: Ref | None
    blocked_reason: str | None
    purchase_order_id: str | None


class ReceiptResult(BaseModel):
    receipt_id: int
    po_id: str
    po_status: str
    quantity: Decimal
    unit: str
    quantity_received: Decimal
    outstanding_quantity: Decimal
    inventory_id: str
    balance_after: Decimal


class HoldCommandResult(BaseModel):
    so_id: str
    status: str
    review_state: str
    version: int


class NotificationOut(BaseModel):
    notification_id: int
    notification_type: str
    title: str
    body: str | None
    entity_type: str | None
    entity_id: str | None
    created_at: datetime
    read_at: datetime | None


class OutboxMessageOut(BaseModel):
    message_id: int
    channel: str
    subject: str | None
    status: str
    entity_type: str | None
    entity_id: str | None
    created_at: datetime


class NotificationList(BaseModel):
    items: list[NotificationOut]
    total: int
    unread: int
    simulated_outbox: list[OutboxMessageOut]
    integration_notice: str


class AuditEventOut(BaseModel):
    event_id: str
    occurred_at: datetime
    actor: Ref | None
    actor_type: str
    action: str
    entity_type: str | None
    entity_id: str | None
    outcome: str
    correlation_id: str | None
    details: dict[str, Any]
    withheld_keys: list[str]


class AuditPage(BaseModel):
    items: list[AuditEventOut]
    total: int
    limit: int
    offset: int
