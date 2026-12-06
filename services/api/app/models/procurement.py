"""Procurement: approval configuration, purchase requests, approval steps,
purchase orders and goods receipts."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Sequence,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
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

APPROVAL_LEVELS = ("DEPT_MANAGER", "FINANCE_MANAGER", "SENIOR_APPROVER")
PR_STATUSES = (
    "Pending Manager Approval",
    "Pending Finance Approval",
    "Pending Senior Approval",
    "Approval Blocked",
    "Approved",
    "Rejected",
    "Cancelled",
)
# Non-terminal statuses: an identical request in one of these is a duplicate (BR06 extension).
PR_OPEN_STATUSES = PR_STATUSES[:4]
PR_PRIORITIES = ("Low", "Normal", "High", "Urgent")
PR_CHANNELS = ("source_import", "web", "chat", "email")
STEP_STATUSES = ("Waiting", "Pending", "Approved", "Rejected", "Cancelled", "Blocked")
PO_STATUSES = ("Open", "Partially Received", "Received", "Cancelled")
PO_RECEIVED_BASIS = ("derived_from_status", "not_recorded_in_source", "goods_receipts")

pr_number_seq = Sequence("purchase_request_number_seq", start=1, minvalue=1, metadata=Base.metadata)
po_number_seq = Sequence("purchase_order_number_seq", start=1, minvalue=1, metadata=Base.metadata)


class ApprovalPolicy(RecordSourceMixin, TimestampMixin, Base):
    """Data-driven approval thresholds (BR01-BR03). A stage is required when the
    PR total is strictly greater than ``threshold_exclusive_aed``."""

    __tablename__ = "approval_policies"
    __table_args__ = (
        CheckConstraint(in_values("approval_level", APPROVAL_LEVELS), name="approval_level"),
        CheckConstraint("sequence >= 1", name="sequence_positive"),
        CheckConstraint("threshold_exclusive_aed >= 0", name="threshold_nonneg"),
        record_source_check(),
    )

    policy_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    approval_level: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    sequence: Mapped[int] = mapped_column(SmallInteger, nullable=False, unique=True)
    threshold_exclusive_aed: Mapped[Decimal] = mapped_column(Money, nullable=False)
    rule_reference: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")


class DepartmentApprover(RecordSourceMixin, TimestampMixin, Base):
    """Explicit routing configuration for the DEPT_MANAGER stage."""

    __tablename__ = "department_approvers"
    __table_args__ = (record_source_check(),)

    department_code: Mapped[str] = mapped_column(
        ForeignKey("departments.department_code"), primary_key=True
    )
    approver_employee_id: Mapped[str] = mapped_column(
        ForeignKey("employees.employee_id"), nullable=False, index=True
    )
    basis: Mapped[str] = mapped_column(Text, nullable=False)
    updated_by_employee_id: Mapped[str | None] = mapped_column(
        ForeignKey("employees.employee_id"), index=True
    )


class PurchaseRequest(RecordSourceMixin, TimestampMixin, Base):
    __tablename__ = "purchase_requests"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("total_value_aed >= 0", name="total_nonneg"),
        CheckConstraint("unit_cost_aed IS NULL OR unit_cost_aed >= 0", name="unit_cost_nonneg"),
        CheckConstraint(in_values("status", PR_STATUSES), name="status"),
        CheckConstraint(in_values("priority", PR_PRIORITIES), name="priority"),
        CheckConstraint(in_values("source_channel", PR_CHANNELS), name="source_channel"),
        CheckConstraint("version >= 1", name="version_positive"),
        # Application-created requests must carry a submission timestamp and a
        # server-side unit-cost snapshot; imported history may not (unknown in source).
        CheckConstraint(
            "record_source <> 'application' OR (submitted_at IS NOT NULL AND unit_cost_aed IS NOT NULL)",
            name="app_pr_complete",
        ),
        # Concurrency backstop for the BR06 open-request extension: at most one
        # open request per requester/vendor/material/quantity.
        Index(
            "uq_purchase_requests_open_duplicate",
            "requester_id", "vendor_id", "material_id", "quantity",
            unique=True,
            postgresql_where=text(in_values("status", PR_OPEN_STATUSES)),
        ),
        Index("ix_purchase_requests_duplicate_lookup",
              "requester_id", "vendor_id", "material_id", "quantity", "request_date"),
        record_source_check(),
    )

    pr_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    request_date: Mapped[date] = mapped_column(Date, nullable=False)  # business date (Asia/Dubai)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    requester_id: Mapped[str] = mapped_column(
        ForeignKey("employees.employee_id"), nullable=False, index=True
    )
    vendor_id: Mapped[str] = mapped_column(
        ForeignKey("vendors.vendor_id"), nullable=False, index=True
    )
    material_id: Mapped[str] = mapped_column(
        ForeignKey("raw_materials.material_id"), nullable=False, index=True
    )
    quantity: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    unit_cost_aed: Mapped[Decimal | None] = mapped_column(UnitCost)
    total_value_aed: Mapped[Decimal] = mapped_column(Money, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    status_reason: Mapped[str | None] = mapped_column(Text)
    # Workbook Approver_ID (the approver recorded against the request), verbatim.
    source_approver_id: Mapped[str | None] = mapped_column(
        ForeignKey("employees.employee_id"), index=True
    )
    priority: Mapped[str] = mapped_column(String(16), nullable=False, server_default="Normal")
    notes: Mapped[str | None] = mapped_column(Text)
    source_channel: Mapped[str] = mapped_column(String(16), nullable=False)
    created_by_actor_type: Mapped[str | None] = mapped_column(String(16))
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")


class ApprovalStep(RecordSourceMixin, TimestampMixin, Base):
    __tablename__ = "approval_steps"
    __table_args__ = (
        UniqueConstraint("pr_id", "sequence", name="uq_approval_steps_pr_sequence"),
        CheckConstraint("sequence >= 1", name="sequence_positive"),
        CheckConstraint(in_values("approval_level", APPROVAL_LEVELS), name="approval_level"),
        CheckConstraint(in_values("status", STEP_STATUSES), name="status"),
        CheckConstraint(
            "status NOT IN ('Approved', 'Rejected') OR approver_id IS NOT NULL",
            name="decision_has_approver",
        ),
        CheckConstraint(
            "status NOT IN ('Approved', 'Rejected') OR decided_at IS NOT NULL "
            "OR source_decision_date IS NOT NULL",
            name="decision_has_date",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        record_source_check(),
    )

    step_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    pr_id: Mapped[str] = mapped_column(
        ForeignKey("purchase_requests.pr_id"), nullable=False, index=True
    )
    sequence: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    approval_level: Mapped[str] = mapped_column(String(20), nullable=False)
    approver_id: Mapped[str | None] = mapped_column(
        ForeignKey("employees.employee_id"), index=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    comment: Mapped[str | None] = mapped_column(Text)
    blocked_reason: Mapped[str | None] = mapped_column(Text)
    # Provenance of imported Approval_Log rows (verbatim values).
    source_approval_id: Mapped[str | None] = mapped_column(String(20), unique=True)
    source_level: Mapped[str | None] = mapped_column(String(50))
    source_decision: Mapped[str | None] = mapped_column(String(50))
    source_decision_date: Mapped[date | None] = mapped_column(Date)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")


class PurchaseOrder(RecordSourceMixin, TimestampMixin, Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("total_value_aed >= 0", name="total_nonneg"),
        CheckConstraint("unit_cost_aed IS NULL OR unit_cost_aed >= 0", name="unit_cost_nonneg"),
        CheckConstraint(
            "quantity_received IS NULL OR (quantity_received >= 0 AND quantity_received <= quantity)",
            name="received_within_ordered",
        ),
        CheckConstraint(
            "(quantity_received IS NULL) = (quantity_received_basis = 'not_recorded_in_source')",
            name="received_basis_consistent",
        ),
        CheckConstraint(in_values("status", PO_STATUSES), name="status"),
        # Application POs: a Received PO has received exactly what was ordered.
        CheckConstraint(
            "record_source = 'source_workbook' OR status <> 'Received' "
            "OR quantity_received = quantity",
            name="received_status_consistent",
        ),
        CheckConstraint(in_values("quantity_received_basis", PO_RECEIVED_BASIS),
                        name="received_basis"),
        # Only imported historical POs may lack a purchase request.
        CheckConstraint(
            "record_source = 'source_workbook' OR purchase_request_id IS NOT NULL",
            name="requires_pr",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        record_source_check(),
    )

    po_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    po_date: Mapped[date] = mapped_column(Date, nullable=False)
    # UNIQUE: at most one PO per purchase request (final double-approval backstop).
    purchase_request_id: Mapped[str | None] = mapped_column(
        ForeignKey("purchase_requests.pr_id"), unique=True
    )
    vendor_id: Mapped[str] = mapped_column(
        ForeignKey("vendors.vendor_id"), nullable=False, index=True
    )
    material_id: Mapped[str] = mapped_column(
        ForeignKey("raw_materials.material_id"), nullable=False, index=True
    )
    quantity: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    unit_cost_aed: Mapped[Decimal | None] = mapped_column(UnitCost)
    total_value_aed: Mapped[Decimal] = mapped_column(Money, nullable=False)
    quantity_received: Mapped[Decimal | None] = mapped_column(Qty)
    quantity_received_basis: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    expected_delivery: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("employees.employee_id"), index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")


class GoodsReceipt(RecordSourceMixin, Base):
    __tablename__ = "goods_receipts"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        record_source_check(),
        # Durable deduplication (risk R21): the client operation id of an
        # application receipt is kept for the life of the receipt, so a retry
        # cannot post twice even after its idempotency record has expired.
        # Scoped per clerk, like idempotency keys themselves (keys are per user).
        UniqueConstraint("po_id", "received_by", "operation_key",
                         name="uq_goods_receipts_po_operation_key"),
    )

    receipt_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # Idempotency-Key of the posting request; NULL only for imported history.
    operation_key: Mapped[str | None] = mapped_column(String(100))
    po_id: Mapped[str] = mapped_column(
        ForeignKey("purchase_orders.po_id"), nullable=False, index=True
    )
    inventory_id: Mapped[str] = mapped_column(
        ForeignKey("inventory_balances.inventory_id"), nullable=False, index=True
    )
    quantity: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    received_by: Mapped[str] = mapped_column(
        ForeignKey("employees.employee_id"), nullable=False, index=True
    )
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
