from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from app.schemas.common import Ref
from app.schemas.workflow import Issue


class ApprovalStepOut(BaseModel):
    step_id: int
    sequence: int
    approval_level: str
    approver: Ref | None
    status: str
    decided_at: datetime | None
    source_decision_date: date | None
    comment: str | None
    blocked_reason: str | None
    record_source: str


class PurchaseRequestOut(BaseModel):
    pr_id: str
    request_date: date
    requester: Ref
    requester_department: str
    vendor: Ref
    material: Ref
    quantity: Decimal
    unit: str
    unit_cost_aed: Decimal | None
    total_value_aed: Decimal | None
    status: str
    is_open: bool
    status_reason: str | None
    current_stage: str | None
    current_approver: Ref | None
    priority: str
    source_channel: str
    record_source: str
    access_basis: list[str] = Field(
        description="Why the caller may see this request (owner, assigned_approver, "
                    "department_approver, read_all)")


class PurchaseRequestActions(BaseModel):
    """What the caller could do now (display aid; every command revalidates)."""

    can_cancel: bool
    decidable_step_id: int | None
    approval_blockers: list[Issue] = Field(
        description="Business reasons the pending stage cannot be approved")


class PurchaseRequestDetail(PurchaseRequestOut):
    version: int
    actions: PurchaseRequestActions
    notes: str | None
    approval_steps: list[ApprovalStepOut]
    purchase_order_id: str | None
    restricted_fields: list[str]


class AssignedApproval(BaseModel):
    pr_id: str
    sequence: int
    approval_level: str
    step_status: str
    request: PurchaseRequestOut
    imported: bool
    eligibility_note: str
    step_id: int
    pr_version: int
    approval_blockers: list[Issue]


class ReceivingDestination(BaseModel):
    inventory_id: str
    warehouse: str
    unit: str
    on_hand_quantity: Decimal


class ReceivingInfo(BaseModel):
    can_receive: bool
    reason: str | None
    destinations: list[ReceivingDestination]


class GoodsReceiptOut(BaseModel):
    receipt_id: int
    inventory_id: str
    warehouse: str
    quantity: Decimal
    received_by: Ref
    received_at: datetime
    notes: str | None


class PurchaseOrderOut(BaseModel):
    po_id: str
    po_date: date
    purchase_request_id: str | None
    vendor: Ref
    material: Ref
    quantity: Decimal
    unit: str
    unit_cost_aed: Decimal | None
    total_value_aed: Decimal | None
    quantity_received: Decimal | None = Field(description="null = not recorded in source")
    quantity_received_basis: str
    outstanding_quantity: Decimal | None
    outstanding_known: bool
    status: str
    is_open: bool
    expected_delivery: date | None
    overdue: bool | None = Field(description="Open and expected delivery before the business date")
    days_overdue: int | None
    created_by: Ref | None
    record_source: str
    receipt_note: str | None


class PurchaseOrderDetail(PurchaseOrderOut):
    goods_receipts: list[GoodsReceiptOut]
    receiving: ReceivingInfo
    restricted_fields: list[str]


class MaterialInbound(BaseModel):
    material: Ref
    unit: str
    known_outstanding_quantity: Decimal
    unknown_outstanding_po_ids: list[str]


class PendingPurchaseOrdersReport(BaseModel):
    as_of: date
    open_count: int
    partially_received_count: int
    overdue_count: int
    unknown_outstanding_count: int
    inbound_by_material: list[MaterialInbound]
    orders: list[PurchaseOrderOut]
    restricted_fields: list[str]
    definition: str
