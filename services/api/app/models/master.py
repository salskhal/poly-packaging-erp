"""Master data: departments, employees, customers, vendors, products, raw materials."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    Base,
    Qty,
    RecordSourceMixin,
    TimestampMixin,
    UnitCost,
    in_values,
    record_source_check,
)

APP_ROLES = ("EMPLOYEE", "MANAGER", "FINANCE", "ADMIN", "SENIOR_APPROVER")
EMPLOYEE_STATUSES = ("Active", "Inactive")
CUSTOMER_STATUSES = ("Active", "On Hold", "Inactive")
VENDOR_STATUSES = ("Active", "Inactive")
PRODUCT_STATUSES = ("Active", "On Hold", "Inactive")


class Department(RecordSourceMixin, TimestampMixin, Base):
    __tablename__ = "departments"
    __table_args__ = (record_source_check(),)

    department_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)


class Employee(RecordSourceMixin, TimestampMixin, Base):
    __tablename__ = "employees"
    __table_args__ = (
        CheckConstraint(in_values("app_role", APP_ROLES), name="app_role"),
        CheckConstraint(in_values("status", EMPLOYEE_STATUSES), name="status"),
        record_source_check(),
    )

    employee_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    department_code: Mapped[str] = mapped_column(
        ForeignKey("departments.department_code"), nullable=False, index=True
    )
    source_role: Mapped[str | None] = mapped_column(String(100))  # verbatim workbook Role
    app_role: Mapped[str] = mapped_column(String(32), nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)


class Customer(RecordSourceMixin, TimestampMixin, Base):
    __tablename__ = "customers"
    __table_args__ = (
        CheckConstraint(in_values("status", CUSTOMER_STATUSES), name="status"),
        record_source_check(),
    )

    customer_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    country: Mapped[str | None] = mapped_column(String(100))
    contact_name: Mapped[str | None] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(254))
    payment_terms: Mapped[str | None] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    # Incremented by a DB trigger each time the row enters 'On Hold' (migration 0003).
    hold_revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")


class Vendor(RecordSourceMixin, TimestampMixin, Base):
    __tablename__ = "vendors"
    __table_args__ = (
        CheckConstraint(in_values("status", VENDOR_STATUSES), name="status"),
        CheckConstraint("lead_time_days IS NULL OR lead_time_days >= 0", name="lead_time_nonneg"),
        record_source_check(),
    )

    vendor_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    country: Mapped[str | None] = mapped_column(String(100))
    category: Mapped[str | None] = mapped_column(String(200))
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    email: Mapped[str | None] = mapped_column(String(254))


class Product(RecordSourceMixin, TimestampMixin, Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint(in_values("status", PRODUCT_STATUSES), name="status"),
        record_source_check(),
    )

    sku: Mapped[str] = mapped_column(String(20), primary_key=True)
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    product_category: Mapped[str | None] = mapped_column(String(100))
    # Resolved from the workbook's Primary_Customer *name* (derived FK)...
    primary_customer_id: Mapped[str | None] = mapped_column(
        ForeignKey("customers.customer_id"), index=True
    )
    # ...while the original name is kept verbatim.
    source_primary_customer_name: Mapped[str | None] = mapped_column(String(200))
    packaging_type: Mapped[str | None] = mapped_column(String(100))
    pack_size: Mapped[str | None] = mapped_column(String(50))
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    hold_revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")


class RawMaterial(RecordSourceMixin, TimestampMixin, Base):
    __tablename__ = "raw_materials"
    __table_args__ = (
        CheckConstraint("unit_cost_aed >= 0", name="unit_cost_nonneg"),
        CheckConstraint("reorder_level >= 0", name="reorder_level_nonneg"),
        record_source_check(),
    )

    material_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str | None] = mapped_column(String(100))
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    preferred_vendor_id: Mapped[str | None] = mapped_column(
        ForeignKey("vendors.vendor_id"), index=True
    )
    unit_cost_aed: Mapped[Decimal] = mapped_column(UnitCost, nullable=False)
    # Material-level reorder threshold: the primary BR05 trigger (decision D1).
    reorder_level: Mapped[Decimal] = mapped_column(Qty, nullable=False)
