"""Central role -> permission map (server-side source of truth).

A permission is necessary but not always sufficient: e.g. APPROVAL_DECIDE only
lets a user reach the decision endpoint; M3 additionally requires that the
caller is the step's assigned approver and is still eligible at decision time.
"""

from __future__ import annotations

from enum import StrEnum


class Permission(StrEnum):
    CATALOG_READ = "catalog:read"
    EMPLOYEE_READ = "employee:read"  # staff directory: identity, department, role, status
    # Commercial values: order prices/totals, PO/PR values, material unit costs,
    # sales intake. Field-level: without it those fields are returned as null.
    COMMERCIAL_READ = "commercial:read"
    INVENTORY_READ = "inventory:read"
    PURCHASE_ORDER_READ = "po:read"
    SALES_READ = "sales:read"
    PRODUCTION_READ = "production:read"
    DOCS_READ = "docs:read"
    PR_CREATE = "pr:create"
    PR_READ_ALL = "pr:read_all"
    APPROVAL_DECIDE = "approval:decide"
    RECEIPT_CREATE = "receipt:create"
    FINANCE_READ = "finance:read"
    SO_HOLD_REVIEW = "so:hold_review"
    AUDIT_READ_ALL = "audit:read_all"
    ADMIN_USERS = "admin:users"
    ADMIN_APPROVAL_CONFIG = "admin:approval_config"
    ASSISTANT_USE = "assistant:use"


_BASE = frozenset({
    Permission.CATALOG_READ, Permission.INVENTORY_READ, Permission.PURCHASE_ORDER_READ,
    Permission.SALES_READ, Permission.PRODUCTION_READ, Permission.DOCS_READ,
    Permission.ASSISTANT_USE, Permission.EMPLOYEE_READ,
})
# Business roles see commercial values; ADMIN does not (decision D5 / L1).
_BUSINESS = _BASE | {Permission.COMMERCIAL_READ}

ROLE_PERMISSIONS: dict[str, frozenset[Permission]] = {
    "EMPLOYEE": _BUSINESS | {Permission.PR_CREATE, Permission.RECEIPT_CREATE},
    "MANAGER": _BUSINESS | {Permission.PR_CREATE, Permission.APPROVAL_DECIDE,
                        Permission.RECEIPT_CREATE, Permission.SO_HOLD_REVIEW},
    "FINANCE": _BUSINESS | {Permission.PR_CREATE, Permission.APPROVAL_DECIDE,
                        Permission.FINANCE_READ, Permission.SO_HOLD_REVIEW,
                        Permission.PR_READ_ALL, Permission.AUDIT_READ_ALL},
    "SENIOR_APPROVER": _BUSINESS | {Permission.PR_CREATE, Permission.APPROVAL_DECIDE},
    # Separation of duties (decision D5): administrators administer. They cannot
    # raise or approve purchases, review holds, read finance data or commercial
    # values, or (M3) change their own role or assign themselves as approvers.
    # PR_READ_ALL lets them inspect requests, with value fields filtered out.
    "ADMIN": _BASE | {Permission.ADMIN_USERS, Permission.ADMIN_APPROVAL_CONFIG,
                      Permission.PR_READ_ALL, Permission.AUDIT_READ_ALL},
}


def permissions_for(role: str) -> frozenset[Permission]:
    """Unknown roles get no permissions (fail closed)."""
    return ROLE_PERMISSIONS.get(role, frozenset())
