from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from app.schemas.common import Ref


class Provenance(BaseModel):
    record_sources: list[str]
    synthetic: bool
    disclosure: str


class InvoiceOut(BaseModel):
    invoice_id: str
    customer: Ref
    sales_order_id: str | None
    issue_date: date
    due_date: date
    amount_aed: Decimal
    amount_paid_aed: Decimal
    outstanding_aed: Decimal = Field(description="amount - paid; 0 for Void invoices")
    status: str
    days_overdue: int = Field(description="Days past due date at as_of (0 if not overdue)")
    aging_bucket: str
    record_source: str
    synthetic: bool
    notes: str | None


class AgingBucket(BaseModel):
    bucket: str
    invoice_count: int
    outstanding_aed: Decimal


class CustomerReceivable(BaseModel):
    customer: Ref
    payment_terms: str | None
    open_invoice_count: int
    outstanding_aed: Decimal
    overdue_aed: Decimal
    oldest_due_date: date
    max_days_overdue: int


class ReceivablesTotals(BaseModel):
    outstanding_aed: Decimal
    overdue_aed: Decimal
    not_yet_due_aed: Decimal
    open_invoice_count: int
    customers_with_outstanding: int


class ReceivablesReport(BaseModel):
    as_of: date
    currency: str
    definition: str
    provenance: Provenance
    totals: ReceivablesTotals
    aging: list[AgingBucket]
    customers: list[CustomerReceivable]
    invoices: list[InvoiceOut]
