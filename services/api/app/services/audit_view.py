"""Read access to the append-only audit trail (audit:read_all: FINANCE, ADMIN).

Metadata is filtered by an allowlist: keys that carry commercial values or free
text typed by a user need ``commercial:read``; unknown keys are never returned.
Receivable values and credentials are not written to audit details at all.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.permissions import Permission
from app.models import AuditEvent, Employee
from app.schemas.common import MAX_PAGE, Ref
from app.schemas.workflow import AuditEventOut, AuditPage
from app.services.access import require
from app.services.auth import AuthContext

OPEN_KEYS = frozenset({
    "approver_id", "balance_after", "basis", "blocked_reason", "capability_group", "channel",
    "code", "codes", "conversation_id", "decision", "draft_id", "duration_ms", "email_id",
    "error_type", "existing_pr_id", "grounding_corrected", "hold_snapshot", "holds",
    "imported_step", "injection_detected", "inventory_id", "level", "material_id", "method",
    "model", "operation", "path", "permission", "po_id", "pr_id", "quantity", "reason",
    "receipt_id", "recovered", "resource", "reviewed_by", "sequence", "status", "status_from",
    "status_to", "step_count", "step_id", "tool_name", "unit", "vendor_id",
})
# Commercial amounts and user-typed text (which may mention amounts).
RESTRICTED_KEYS = frozenset({"total_value_aed", "unit_cost_aed", "comment", "review_reason"})


def filter_details(ctx: AuthContext, details: object) -> tuple[dict, list[str]]:
    if not isinstance(details, dict):
        return {}, []
    allowed = OPEN_KEYS | (RESTRICTED_KEYS if ctx.has(Permission.COMMERCIAL_READ) else frozenset())
    shown = {k: v for k, v in details.items() if k in allowed}
    return shown, sorted(set(details) - set(shown))


def list_events(db: Session, ctx: AuthContext, *, entity_type: str | None = None,
                entity_id: str | None = None, action: str | None = None,
                outcome: str | None = None, actor_id: str | None = None, limit: int = 50,
                offset: int = 0) -> AuditPage:
    require(db, ctx, Permission.AUDIT_READ_ALL, resource="audit")
    stmt = select(AuditEvent)
    for column, value in ((AuditEvent.entity_type, entity_type), (AuditEvent.entity_id, entity_id),
                          (AuditEvent.outcome, outcome),
                          (AuditEvent.actor_employee_id, actor_id)):
        if value:
            stmt = stmt.where(column == value)
    if action:
        stmt = stmt.where(AuditEvent.action.startswith(action, autoescape=True))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    limit = min(limit, MAX_PAGE)
    rows = db.scalars(stmt.order_by(AuditEvent.occurred_at.desc(), AuditEvent.event_id)
                      .limit(limit).offset(offset)).all()
    names = dict(db.execute(select(Employee.employee_id, Employee.full_name)).all())
    items = []
    for e in rows:
        shown, withheld = filter_details(ctx, e.details)
        items.append(AuditEventOut(
            event_id=str(e.event_id), occurred_at=e.occurred_at,
            actor=Ref(id=e.actor_employee_id,
                      name=names.get(e.actor_employee_id, e.actor_employee_id))
            if e.actor_employee_id else None,
            actor_type=e.actor_type, action=e.action, entity_type=e.entity_type,
            entity_id=e.entity_id, outcome=e.outcome, correlation_id=e.correlation_id,
            details=shown, withheld_keys=withheld))
    return AuditPage(items=items, total=total, limit=limit, offset=offset)
