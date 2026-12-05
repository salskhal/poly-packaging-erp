from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from app.schemas.inventory import LowStockSummary
from app.schemas.sales import MonthTotals


class InventoryOverview(BaseModel):
    raw_materials: LowStockSummary
    finished_goods_below_warehouse_reorder: list[str]
    products_without_inventory_record: list[str]


class PurchasingOverview(BaseModel):
    pending_purchase_orders: int
    overdue_purchase_orders: int
    unknown_outstanding_purchase_orders: int


class SalesOverview(BaseModel):
    open_orders: int
    requiring_attention: int
    blocked: int
    delayed: int
    at_risk: int
    overdue: int


class ProductionOverview(BaseModel):
    counts_by_status: dict[str, int]
    behind_schedule: list[str]


class RequestsOverview(BaseModel):
    my_open_requests: int
    pending_approvals_assigned_to_me: int | None


class ReceivablesOverview(BaseModel):
    outstanding_aed: Decimal
    overdue_aed: Decimal
    customers_with_outstanding: int
    synthetic: bool


class Overview(BaseModel):
    as_of: date
    business_timezone: str
    inventory: InventoryOverview | None
    purchasing: PurchasingOverview | None
    sales: SalesOverview | None
    production: ProductionOverview | None
    requests: RequestsOverview
    sales_this_month: MonthTotals | None
    receivables: ReceivablesOverview | None
    omitted_sections: list[str] = Field(
        description="Sections the caller's role may not see (omitted, never shown as zero)")
    open_tasks: int


class Task(BaseModel):
    task_id: str = Field(description="Deterministic id derived from the source record")
    task_type: str
    priority: str
    title: str
    detail: str
    entity_type: str
    entity_id: str
    audience: str = Field(description="Why this caller sees the task")


class TaskList(BaseModel):
    as_of: date
    tasks: list[Task]
    derivation: str
