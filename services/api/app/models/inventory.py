"""Inventory balances (polymorphic item) and the append-only movement ledger."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    Base,
    Qty,
    RecordSourceMixin,
    TimestampMixin,
    in_values,
    record_source_check,
)

ITEM_TYPES = ("RAW_MATERIAL", "FINISHED_GOOD")
MOVEMENT_TYPES = ("OPENING_BALANCE", "GOODS_RECEIPT", "ADJUSTMENT", "ISSUE")
ACTOR_TYPES = ("human", "agent_tool", "system")


class InventoryBalance(RecordSourceMixin, TimestampMixin, Base):
    __tablename__ = "inventory_balances"
    __table_args__ = (
        CheckConstraint(in_values("item_type", ITEM_TYPES), name="item_type"),
        # Exactly one of material_id / sku, consistent with item_type.
        CheckConstraint(
            "(item_type = 'RAW_MATERIAL' AND material_id IS NOT NULL AND sku IS NULL) OR "
            "(item_type = 'FINISHED_GOOD' AND sku IS NOT NULL AND material_id IS NULL)",
            name="exactly_one_item",
        ),
        CheckConstraint("on_hand_qty >= 0", name="on_hand_nonneg"),
        CheckConstraint("target_stock_qty IS NULL OR target_stock_qty >= 0", name="target_nonneg"),
        CheckConstraint(
            "warehouse_reorder_level IS NULL OR warehouse_reorder_level >= 0",
            name="wh_reorder_nonneg",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        # Separate partial unique indexes: a nullable composite unique would let
        # duplicates through because NULLs never compare equal.
        Index("uq_inventory_balances_material_warehouse", "material_id", "warehouse",
              unique=True, postgresql_where=text("material_id IS NOT NULL")),
        Index("uq_inventory_balances_sku_warehouse", "sku", "warehouse",
              unique=True, postgresql_where=text("sku IS NOT NULL")),
        record_source_check(),
    )

    inventory_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    item_type: Mapped[str] = mapped_column(String(16), nullable=False)
    material_id: Mapped[str | None] = mapped_column(ForeignKey("raw_materials.material_id"))
    sku: Mapped[str | None] = mapped_column(ForeignKey("products.sku"))
    source_item_type: Mapped[str | None] = mapped_column(String(50))  # verbatim workbook value
    source_item_name: Mapped[str | None] = mapped_column(String(200))
    warehouse: Mapped[str] = mapped_column(String(20), nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    on_hand_qty: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    target_stock_qty: Mapped[Decimal | None] = mapped_column(Qty)
    # Workbook Inventory.Reorder_Level: warehouse-level minimum (not the BR05 trigger).
    warehouse_reorder_level: Mapped[Decimal | None] = mapped_column(Qty)
    source_last_updated: Mapped[date | None] = mapped_column(Date)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")


class InventoryMovement(RecordSourceMixin, Base):
    """Append-only ledger. The runtime DB role has no UPDATE/DELETE on it."""

    __tablename__ = "inventory_movements"
    __table_args__ = (
        CheckConstraint(in_values("movement_type", MOVEMENT_TYPES), name="movement_type"),
        CheckConstraint(in_values("actor_type", ACTOR_TYPES), name="actor_type"),
        CheckConstraint("quantity_delta <> 0 OR movement_type = 'OPENING_BALANCE'",
                        name="delta_nonzero"),
        CheckConstraint("balance_after >= 0", name="balance_after_nonneg"),
        CheckConstraint(
            "(movement_type = 'GOODS_RECEIPT') = (goods_receipt_id IS NOT NULL)",
            name="receipt_link",
        ),
        CheckConstraint("movement_type <> 'GOODS_RECEIPT' OR quantity_delta > 0",
                        name="receipt_positive"),
        # One opening balance per inventory row.
        Index("uq_inventory_movements_opening", "inventory_id", unique=True,
              postgresql_where=text("movement_type = 'OPENING_BALANCE'")),
        record_source_check(),
    )

    movement_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    inventory_id: Mapped[str] = mapped_column(
        ForeignKey("inventory_balances.inventory_id"), nullable=False, index=True
    )
    movement_type: Mapped[str] = mapped_column(String(20), nullable=False)
    quantity_delta: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(Qty, nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    goods_receipt_id: Mapped[int | None] = mapped_column(
        ForeignKey("goods_receipts.receipt_id"), unique=True
    )
    reference_type: Mapped[str | None] = mapped_column(String(40))
    reference_id: Mapped[str | None] = mapped_column(String(40))
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_employee_id: Mapped[str | None] = mapped_column(
        ForeignKey("employees.employee_id"), index=True
    )
    reason: Mapped[str | None] = mapped_column(Text)
    correlation_id: Mapped[str | None] = mapped_column(String(64))
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
