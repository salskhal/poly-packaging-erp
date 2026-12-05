from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, Field

from app.schemas.common import QtyByUnit, Ref


class CoverageStatus(StrEnum):
    SUFFICIENT = "SUFFICIENT"
    BELOW_REORDER_UNCOVERED = "BELOW_REORDER_UNCOVERED"
    BELOW_REORDER_COVERED_BY_INBOUND = "BELOW_REORDER_COVERED_BY_INBOUND"
    BELOW_REORDER_INBOUND_UNCONFIRMED = "BELOW_REORDER_INBOUND_UNCONFIRMED"


class InventoryBalanceOut(BaseModel):
    inventory_id: str
    item_type: str
    item: Ref
    warehouse: str
    unit: str
    on_hand_qty: Decimal
    target_stock_qty: Decimal | None
    warehouse_reorder_level: Decimal | None = Field(
        description="Workbook Inventory.Reorder_Level: warehouse-level minimum, shown for "
                    "reference. Not the BR05 trigger for raw materials (decision D1)")
    below_warehouse_reorder: bool | None
    material_reorder_level: Decimal | None = Field(
        description="Raw_Materials.Reorder_Level (material-level BR05 threshold); null for "
                    "finished goods")
    source_last_updated: date | None
    record_source: str


class MovementOut(BaseModel):
    movement_id: int
    movement_type: str
    quantity_delta: Decimal
    balance_after: Decimal
    effective_date: date
    reference_type: str | None
    reference_id: str | None
    actor_type: str
    actor_employee_id: str | None
    reason: str | None
    occurred_at: datetime
    record_source: str


class InventoryBalanceDetail(InventoryBalanceOut):
    movements: list[MovementOut]


class InboundPurchaseOrder(BaseModel):
    po_id: str
    status: str
    vendor: Ref
    ordered_quantity: Decimal
    unit: str
    received_quantity: Decimal | None
    outstanding_quantity: Decimal | None = Field(
        description="null when the received quantity is unknown or the unit is not compatible")
    outstanding_known: bool
    unknown_reason: str | None
    expected_delivery: date | None
    overdue: bool | None


class WarehousePosition(BaseModel):
    inventory_id: str
    warehouse: str
    unit: str
    on_hand_qty: Decimal
    warehouse_reorder_level: Decimal | None
    below_warehouse_reorder: bool | None
    unit_compatible: bool


class MaterialStockPosition(BaseModel):
    material_id: str
    name: str
    unit: str
    preferred_vendor: Ref | None
    has_inventory_record: bool
    on_hand: Decimal = Field(description="Sum of compatible-unit warehouse balances")
    material_reorder_level: Decimal
    below_reorder: bool = Field(description="BR05: on_hand strictly below material_reorder_level")
    shortfall: Decimal = Field(description="max(material_reorder_level - on_hand, 0)")
    known_inbound_quantity: Decimal
    unknown_inbound_exists: bool
    coverage_status: CoverageStatus
    shortfall_after_known_inbound: Decimal = Field(
        description="max(reorder - on_hand - known inbound, 0); excludes unknown inbound")
    remaining_shortfall: Decimal | None = Field(
        description="Uncovered quantity; null when genuinely indeterminate (unknown inbound)")
    partially_covered: bool = Field(
        description="Known inbound exists but does not close the shortfall")
    warehouses: list[WarehousePosition]
    inbound_purchase_orders: list[InboundPurchaseOrder]
    excluded_incompatible_unit_rows: list[str]
    explanation: str


class LowStockSummary(BaseModel):
    materials_evaluated: int
    below_reorder: list[str]
    uncovered: list[str]
    covered_by_known_inbound: list[str]
    inbound_unconfirmed: list[str]
    sufficient: list[str]


class LowStockReport(BaseModel):
    as_of: date
    rule: str
    summary: LowStockSummary
    materials: list[MaterialStockPosition]
    disclosures: list[str]


class UnitTotals(BaseModel):
    key: str
    totals: list[QtyByUnit]
    balance_rows: int


class FinishedGoodPosition(BaseModel):
    sku: str
    product_name: str
    product_status: str
    has_inventory_record: bool
    on_hand: list[QtyByUnit]
    warehouses: list[WarehousePosition]
    below_warehouse_reorder: bool | None


class InventorySummary(BaseModel):
    as_of: date
    by_item_type: list[UnitTotals]
    by_warehouse: list[UnitTotals]
    raw_materials: LowStockSummary
    finished_goods: list[FinishedGoodPosition]
    note: str
