"""Declarative base, naming convention and shared column helpers."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, MetaData, Numeric, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

# Decimal types: never float for money or quantities.
Money = Numeric(14, 2)  # AED amounts
UnitCost = Numeric(14, 4)  # AED per unit
Qty = Numeric(14, 3)  # stock / order quantities

# Provenance of every business row.
RECORD_SOURCES = ("source_workbook", "derived_from_source", "synthetic_supplement", "application")


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def in_values(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join("'" + v.replace("'", "''") + "'" for v in values)
    return f"{column} IN ({quoted})"


def record_source_check(allowed: tuple[str, ...] = RECORD_SOURCES) -> CheckConstraint:
    return CheckConstraint(in_values("record_source", allowed), name="record_source")


class RecordSourceMixin:
    record_source: Mapped[str] = mapped_column(String(32), nullable=False)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Maintained by the ORM on every UPDATE (onupdate) - raw SQL must set it explicitly.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


__all__ = ["Base", "Decimal", "Money", "UnitCost", "Qty", "RECORD_SOURCES", "in_values",
           "record_source_check", "RecordSourceMixin", "TimestampMixin"]
