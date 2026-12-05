"""Shared response building blocks.

Decimals are serialised as JSON strings (Pydantic default) so that quantities
and AED amounts keep their exact scale; clients must not parse them as floats
for arithmetic.
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field

MAX_PAGE = 200


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int
    restricted_fields: list[str] = Field(
        default_factory=list,
        description="Fields withheld (returned as null) because of the caller's role")


class Ref(BaseModel):
    """A related entity: identifier plus display name (and status where useful)."""

    id: str
    name: str
    status: str | None = None


class QtyByUnit(BaseModel):
    """Quantities are only ever summed within one unit of measure."""

    unit: str
    quantity: Decimal
