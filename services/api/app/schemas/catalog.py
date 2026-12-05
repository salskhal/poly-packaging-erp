from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from app.schemas.common import Ref
from app.schemas.finance import CustomerReceivable
from app.schemas.inventory import CoverageStatus, FinishedGoodPosition, MaterialStockPosition


class OrderLine(BaseModel):
    """Compact related order (sales, purchase or production)."""

    id: str
    date: date
    status: str
    item: Ref
    quantity: Decimal
    unit: str
    total_value_aed: Decimal | None = None
    due_date: date | None = None
    attention_level: str | None = None


class CustomerOut(BaseModel):
    customer_id: str
    name: str
    country: str | None
    contact_name: str | None
    email: str | None
    payment_terms: str | None
    status: str
    on_hold: bool
    record_source: str


class CustomerDetail(CustomerOut):
    products: list[Ref]
    sales_orders: list[OrderLine]
    hold_note: str | None
    receivables: CustomerReceivable | None = Field(
        description="Finance only (finance:read); null otherwise")
    restricted_fields: list[str]


class VendorOut(BaseModel):
    vendor_id: str
    name: str
    country: str | None
    category: str | None
    lead_time_days: int | None
    status: str
    active: bool
    email: str | None
    record_source: str


class VendorDetail(VendorOut):
    preferred_for_materials: list[Ref]
    purchase_orders: list[OrderLine]
    status_note: str | None
    restricted_fields: list[str]


class ProductOut(BaseModel):
    sku: str
    product_name: str
    product_category: str | None
    primary_customer: Ref | None
    source_primary_customer_name: str | None
    packaging_type: str | None
    pack_size: str | None
    status: str
    record_source: str


class ProductDetail(ProductOut):
    stock: FinishedGoodPosition | None
    sales_orders: list[OrderLine]
    production_orders: list[OrderLine]
    restricted_fields: list[str]


class RawMaterialOut(BaseModel):
    material_id: str
    name: str
    category: str | None
    unit: str
    preferred_vendor: Ref | None
    unit_cost_aed: Decimal | None
    material_reorder_level: Decimal
    on_hand: Decimal | None
    below_reorder: bool | None
    coverage_status: CoverageStatus | None
    record_source: str


class RawMaterialDetail(RawMaterialOut):
    position: MaterialStockPosition | None
    purchase_orders: list[OrderLine]
    restricted_fields: list[str]


class EmployeeAccount(BaseModel):
    has_account: bool
    account_active: bool | None


class EmployeeOut(BaseModel):
    employee_id: str
    full_name: str
    department_code: str
    department_name: str
    source_role: str | None
    app_role: str
    email: str
    status: str
    record_source: str
    account: EmployeeAccount | None = Field(
        description="Administrators only (admin:users). Never includes credentials, session "
                    "or lockout data")


class EmployeeDetail(EmployeeOut):
    department_approver_for: list[str]
