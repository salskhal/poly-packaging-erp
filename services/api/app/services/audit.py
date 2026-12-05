"""Audit event writer. Events are added to the caller's transaction."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import correlation_id_var
from app.models import AuditEvent


def record(db: Session, *, action: str, outcome: str, actor_employee_id: str | None = None,
           actor_type: str = "human", entity_type: str | None = None,
           entity_id: str | None = None, details: dict[str, Any] | None = None,
           on_behalf_of_employee_id: str | None = None) -> None:
    db.add(AuditEvent(action=action, outcome=outcome, actor_employee_id=actor_employee_id,
                      actor_type=actor_type, entity_type=entity_type, entity_id=entity_id,
                      details=details, on_behalf_of_employee_id=on_behalf_of_employee_id,
                      correlation_id=correlation_id_var.get()))
