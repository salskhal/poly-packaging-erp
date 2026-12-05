"""Authorisation helpers used inside business services.

Services enforce permissions themselves (not only the routers), so the same
checks apply when the M4 agent tools call the services directly. Routers stay
thin and simply pass the authenticated context through.
"""

from __future__ import annotations

from dataclasses import replace

from sqlalchemy.orm import Session

from app.core.errors import NotFound, PermissionDenied
from app.core.permissions import Permission
from app.services import audit
from app.services.auth import AuthContext

# Never available to an AI-initiated context: no approval, receipt, hold release or
# administration tool may exist for the assistant.
HUMAN_ONLY_PERMISSIONS = frozenset({
    Permission.APPROVAL_DECIDE, Permission.RECEIPT_CREATE, Permission.SO_HOLD_REVIEW,
    Permission.ADMIN_USERS, Permission.ADMIN_APPROVAL_CONFIG,
})


def agent_context(ctx: AuthContext) -> AuthContext:
    """The context an M4 agent tool must use: the end user's identity, marked as
    agent-initiated and stripped of every human-only permission."""
    return replace(ctx, actor_type="agent_tool",
                   permissions=ctx.permissions - HUMAN_ONLY_PERMISSIONS)


def can(ctx: AuthContext, permission: Permission) -> bool:
    return ctx.has(permission)


def require(db: Session, ctx: AuthContext, permission: Permission, *, resource: str) -> None:
    """Raise 403 (and audit the denial) unless the caller holds ``permission``."""
    if ctx.has(permission):
        return
    audit.record(db, action="authz.permission_denied", outcome="denied",
                 actor_employee_id=ctx.employee_id, actor_type=ctx.actor_type,
                 details={"permission": permission.value, "resource": resource})
    db.commit()
    raise PermissionDenied("You do not have permission to perform this action")


def out_of_scope(db: Session, ctx: AuthContext, *, entity_type: str, entity_id: str) -> NotFound:
    """A record exists but is outside the caller's scope: answer exactly like a
    missing record (no existence disclosure) and audit the attempt."""
    audit.record(db, action="authz.resource_out_of_scope", outcome="denied",
                 actor_employee_id=ctx.employee_id, actor_type=ctx.actor_type,
                 entity_type=entity_type,
                 entity_id=entity_id)
    db.commit()
    return not_found(entity_type, entity_id)


def not_found(entity_type: str, entity_id: str) -> NotFound:
    label = entity_type.replace("_", " ")
    return NotFound(f"No {label} found with id {entity_id!r}")


def commercial(ctx: AuthContext, value):  # type: ignore[no-untyped-def]
    """Field-level filter for commercial values (prices, costs, order values)."""
    return value if ctx.has(Permission.COMMERCIAL_READ) else None


def commercial_restrictions(ctx: AuthContext, fields: list[str]) -> list[str]:
    return [] if ctx.has(Permission.COMMERCIAL_READ) else fields
