"""Sales orders (with BR07 hold-review fields), production orders and the
synthetic customer-invoice supplement."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    Base,
    Money,
    Qty,
    RecordSourceMixin,
    TimestampMixin,
    UnitCost,
    in_values,
    record_source_check,
)

SO_STATUSES = ("In Production", "Pending Inventory", "Ready to Dispatch", "On Hold",
               "Released", "Dispatched", "Cancelled")
HOLD_REVIEW_DECISIONS = ("Released", "Kept On Hold")
MO_STATUSES = ("Planned", "In Progress", "Completed", "On Hold", "Cancelled")
INVOICE_STATUSES = ("Open", "Partially Paid", "Paid", "Void")


class SalesOrder(RecordSourceMixin, TimestampMixin, Base):
    __tablename__ = "sales_orders"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price_aed >= 0", name="unit_price_nonneg"),
        CheckConstraint("total_value_aed >= 0", name="total_nonneg"),
        CheckConstraint(in_values("status", SO_STATUSES), name="status"),
        CheckConstraint(
            "hold_review_decision IS NULL OR " + in_values("hold_review_decision",
                                                           HOLD_REVIEW_DECISIONS),
            name="hold_review_decision",
        ),
        CheckConstraint(
            "(hold_review_decision IS NULL) = (hold_reviewed_by IS NULL) AND "
            "(hold_review_decision IS NULL) = (hold_reviewed_at IS NULL)",
            name="hold_review_complete",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        record_source_check(),
    )

    so_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    customer_id: Mapped[str] = mapped_column(
        ForeignKey("customers.customer_id"), nullable=False, index=True
    )
    sku: Mapped[str] = mapped_column(ForeignKey("products.sku"), nullable=False, index=True)
    quantity: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    unit_price_aed: Mapped[Decimal] = mapped_column(UnitCost, nullable=False)
    total_value_aed: Mapped[Decimal] = mapped_column(Money, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    requested_delivery: Mapped[date | None] = mapped_column(Date)
    # BR07: most recent authorised hold review (full history lives in audit_events).
    hold_review_decision: Mapped[str | None] = mapped_column(String(16))
    hold_reviewed_by: Mapped[str | None] = mapped_column(
        ForeignKey("employees.employee_id"), index=True
    )
    hold_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hold_review_reason: Mapped[str | None] = mapped_column(Text)
    # The hold state the review decided on (revision snapshot, risk R20).
    hold_reviewed_snapshot: Mapped[str | None] = mapped_column(String(200))
    # Incremented by a DB trigger each time the row enters 'On Hold' (migration 0003).
    hold_revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")


class ProductionOrder(RecordSourceMixin, TimestampMixin, Base):
    __tablename__ = "production_orders"
    __table_args__ = (
        CheckConstraint("planned_quantity > 0", name="planned_quantity_positive"),
        CheckConstraint(in_values("status", MO_STATUSES), name="status"),
        record_source_check(),
    )

    mo_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    created_date: Mapped[date] = mapped_column(Date, nullable=False)
    sku: Mapped[str] = mapped_column(ForeignKey("products.sku"), nullable=False, index=True)
    planned_quantity: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    target_completion: Mapped[date | None] = mapped_column(Date)
    sales_order_id: Mapped[str | None] = mapped_column(
        ForeignKey("sales_orders.so_id"), index=True
    )


class CustomerInvoice(RecordSourceMixin, TimestampMixin, Base):
    """Receivables. The workbook has none: rows are a labelled synthetic supplement (D2)."""

    __tablename__ = "customer_invoices"
    __table_args__ = (
        CheckConstraint("amount_aed > 0", name="amount_positive"),
        CheckConstraint("amount_paid_aed >= 0 AND amount_paid_aed <= amount_aed",
                        name="paid_within_amount"),
        CheckConstraint("due_date >= issue_date", name="due_after_issue"),
        CheckConstraint(in_values("status", INVOICE_STATUSES), name="status"),
        record_source_check(("synthetic_supplement", "application")),
    )

    invoice_id: Mapped[str] = mapped_column(String(30), primary_key=True)
    customer_id: Mapped[str] = mapped_column(
        ForeignKey("customers.customer_id"), nullable=False, index=True
    )
    sales_order_id: Mapped[str | None] = mapped_column(
        ForeignKey("sales_orders.so_id"), index=True
    )
    issue_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount_aed: Mapped[Decimal] = mapped_column(Money, nullable=False)
    amount_paid_aed: Mapped[Decimal] = mapped_column(Money, nullable=False, server_default="0")
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
