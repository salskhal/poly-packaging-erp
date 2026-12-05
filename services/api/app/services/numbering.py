"""PR and PO identifiers (decision D8).

``<PREFIX>-<business year>-<n>``: the year comes from the business clock
(Asia/Dubai); ``n`` from a PostgreSQL sequence that increases across years and
is never reset. Sequences are not transactional, so a rolled-back command
leaves a gap, which is acceptable for these identifiers.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.procurement import po_number_seq, pr_number_seq

_SEQUENCES = {"PR": pr_number_seq, "PO": po_number_seq}


def next_number(db: Session, prefix: str, today: date) -> str:
    n = db.scalar(select(_SEQUENCES[prefix].next_value()))
    return f"{prefix}-{today.year}-{n:03d}"
