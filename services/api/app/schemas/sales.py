from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, Field

from app.schemas.common import QtyByUnit, Ref


class AttentionCategory(StrEnum):
    BLOCKED = "BLOCKED"  # BR07 holds: cannot proceed without an authorised review
    DELAYED = "DELAYED"  # a date has already been missed
    AT_RISK = "AT_RISK"  # a recorded state threatens fulfilment


class AttentionLevel(StrEnum):
    BLOCKED = "BLOCKED"
    DELAYED = "DELAYED"
    AT_RISK = "AT_RISK"
    NONE = "NONE"


class AttentionReason(BaseModel):
    code: str
    category: AttentionCategory
    message: str


class Attention(BaseModel):
    requires_attention: bool
    level: AttentionLevel = Field(description="Most severe category: BLOCKED > DELAYED > AT_RISK")
    is_blocked: bool
    is_overdue: bool = Field(description="Requested delivery date has passed (distinct from blocked)")
    is_at_risk: bool
    reasons: list[AttentionReason]


class HoldStatus(BaseModel):
    customer_on_hold: bool
    order_on_hold: bool
    product_on_hold: bool
    review_required: bool = Field(description="BR07: release needs an authorised hold review")
    review_state: str = Field(
        description="NOT_APPLICABLE, REVIEW_REQUIRED, REVIEW_STALE, KEPT_ON_HOLD, "
                    "RELEASE_AUTHORISED or RELEASED")
    last_review_decision: str | None
    last_reviewed_by: Ref | None
    last_reviewed_at: datetime | None
    last_review_reason: str | None = Field(description="Shown to hold reviewers only")
    can_review: bool = Field(description="The caller may record a review now")
    release_available: bool = Field(description="The caller may release the order now")
    hold_token: str | None = Field(description="Send back with a review or release")
    note: str | None


class LinkedProductionOrder(BaseModel):
    mo_id: str
    status: str
    planned_quantity: Decimal
    unit: str
    target_completion: date | None


class SalesOrderOut(BaseModel):
    so_id: str
    order_date: date
    customer: Ref
    product: Ref
    quantity: Decimal
    unit: str
    unit_price_aed: Decimal | None
    total_value_aed: Decimal | None
    status: str
    requested_delivery: date | None
    finished_goods_on_hand: Decimal | None = Field(
        description="Compatible-unit finished-goods stock for the SKU; null = no inventory record")
    production_orders: list[LinkedProductionOrder]
    hold: HoldStatus
    attention: Attention
    record_source: str


class SalesOrderDetail(SalesOrderOut):
    restricted_fields: list[str]


class AttentionReport(BaseModel):
    as_of: date
    business_timezone: str
    counts: dict[str, int]
    orders: list[SalesOrderOut]
    definitions: dict[str, str]
    restricted_fields: list[str]


class SalesStatusTotal(BaseModel):
    status: str
    order_count: int
    value_aed: Decimal


class MonthlySalesOrder(BaseModel):
    so_id: str
    order_date: date
    customer: Ref
    status: str
    total_value_aed: Decimal
    on_hold: bool
    cancelled: bool


class MonthTotals(BaseModel):
    month: str
    period_start: date
    period_end_exclusive: date
    order_count: int
    gross_order_intake_aed: Decimal = Field(description="All non-cancelled orders booked in the month")
    on_hold_order_count: int
    on_hold_value_aed: Decimal
    order_intake_excluding_on_hold_aed: Decimal
    cancelled_order_count: int
    cancelled_value_aed: Decimal


class MonthlySalesReport(BaseModel):
    metric: str
    definition: str
    currency: str
    as_of: date
    business_timezone: str
    is_current_month: bool
    is_partial_month: bool
    current: MonthTotals
    previous: MonthTotals
    by_status: list[SalesStatusTotal]
    orders: list[MonthlySalesOrder]
    disclosures: list[str]


class ProductionOrderOut(BaseModel):
    mo_id: str
    created_date: date
    product: Ref
    planned_quantity: Decimal
    unit: str
    status: str
    target_completion: date | None
    sales_order_id: str | None
    sales_order_requested_delivery: date | None
    behind_schedule: bool = Field(description="Not completed/cancelled and target date has passed")
    target_after_requested_delivery: bool
    record_source: str


class ProductionStatusReport(BaseModel):
    as_of: date
    counts_by_status: dict[str, int]
    behind_schedule: list[str]
    planned_quantity_by_status: dict[str, list[QtyByUnit]]
    orders: list[ProductionOrderOut]
