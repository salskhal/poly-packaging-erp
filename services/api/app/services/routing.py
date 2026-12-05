"""Approval policy (BR01-BR03) and approver eligibility.

Thresholds come from the ``approval_policies`` table; approvers come from the
organisational configuration and current employee/account records. Used by
preview, submission and every decision.

Selection rules (deterministic):
- DEPT_MANAGER: the approver configured in ``department_approvers`` for the
  requester's department (departments without a manager carry an explicit
  Procurement-manager fallback row); no other substitution.
- FINANCE_MANAGER: eligible FINANCE-role employees, source role "Finance
  Manager" first, then lowest employee id.
- SENIOR_APPROVER: eligible SENIOR_APPROVER-role employees, lowest employee id.
Never eligible: the requester, inactive employees, disabled accounts, a wrong
current role (administrators included), or someone who already approved an
earlier stage of the same request.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Permission, permissions_for
from app.models import ApprovalPolicy, DepartmentApprover, Employee, UserAccount
from app.models.procurement import APPROVAL_LEVELS

LEVEL_ROLE = {"DEPT_MANAGER": "MANAGER", "FINANCE_MANAGER": "FINANCE",
              "SENIOR_APPROVER": "SENIOR_APPROVER"}
LEVEL_STATUS = {"DEPT_MANAGER": "Pending Manager Approval",
                "FINANCE_MANAGER": "Pending Finance Approval",
                "SENIOR_APPROVER": "Pending Senior Approval"}
LEVEL_LABEL = {"DEPT_MANAGER": "department manager", "FINANCE_MANAGER": "finance manager",
               "SENIOR_APPROVER": "senior approver"}


@dataclass(frozen=True)
class Stage:
    level: str
    approver_id: str | None
    blocked_reason: str | None


def level_order(level: str) -> int:
    return APPROVAL_LEVELS.index(level)


def required_levels(db: Session, total: Decimal) -> list[str]:
    """Levels whose active policy threshold the value strictly exceeds, in order."""
    rows = db.scalars(select(ApprovalPolicy).where(ApprovalPolicy.is_active)
                      .order_by(ApprovalPolicy.sequence)
                      .execution_options(populate_existing=True))
    return [p.approval_level for p in rows if total > p.threshold_exclusive_aed]


def _account(db: Session, employee_id: str, lock: bool):  # type: ignore[no-untyped-def]
    stmt = (select(Employee, UserAccount)
            .join(UserAccount, UserAccount.employee_id == Employee.employee_id)
            .where(Employee.employee_id == employee_id)
            .execution_options(populate_existing=True))
    return db.execute(stmt.with_for_update(read=True) if lock else stmt).first()


def ineligibility(db: Session, employee_id: str, level: str, requester_id: str, *,
                  already_approved: Collection[str] = (), lock: bool = False) -> str | None:
    """Why this employee may not decide this stage now; None if eligible."""
    if employee_id == requester_id:
        return f"{employee_id} raised the request and cannot approve it"
    if employee_id in already_approved:
        return f"{employee_id} already approved an earlier stage of this request"
    row = _account(db, employee_id, lock)
    if row is None:
        return f"{employee_id} has no user account"
    emp, account = row
    if emp.status != "Active":
        return f"{employee_id} is not an active employee"
    if not account.is_active:
        return f"the account of {employee_id} is disabled"
    if emp.app_role != LEVEL_ROLE[level]:
        return f"{employee_id} does not currently hold the {LEVEL_ROLE[level]} role"
    if Permission.APPROVAL_DECIDE not in permissions_for(emp.app_role):
        return f"the role of {employee_id} may not approve"
    return None


def resolve_stage(db: Session, level: str, requester: Employee, *,
                  already_approved: Collection[str] = (), lock: bool = False) -> Stage:
    label = LEVEL_LABEL[level]
    if level == "DEPT_MANAGER":
        config = db.get(DepartmentApprover, requester.department_code, populate_existing=True)
        if config is None:
            return Stage(level, None, "No department approver is configured for department "
                                      f"{requester.department_code}")
        candidates = [config.approver_employee_id]
    else:
        found = db.scalars(select(Employee).where(Employee.app_role == LEVEL_ROLE[level])).all()
        candidates = [e.employee_id for e in sorted(
            found, key=lambda e: (e.source_role != "Finance Manager", e.employee_id))]
    reasons = []
    for candidate in candidates:
        why = ineligibility(db, candidate, level, requester.employee_id,
                            already_approved=already_approved, lock=lock)
        if why is None:
            return Stage(level, candidate, None)
        reasons.append(why)
    detail = "; ".join(reasons) if reasons else "nobody holds the required role"
    return Stage(level, None, f"No eligible {label}: {detail}")


def plan(db: Session, total: Decimal, requester: Employee, *, lock: bool = False) -> list[Stage]:
    return [resolve_stage(db, level, requester, lock=lock) for level in required_levels(db, total)]
