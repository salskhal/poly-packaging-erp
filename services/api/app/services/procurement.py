"""Procurement read services: purchase requests (resource-scoped), assigned
approvals and purchase orders.

Purchase-request scope (decision L3):
- ``pr:read_all`` (FINANCE, ADMIN): every request; ADMIN without commercial values.
- everyone: requests they raised (ownership);
- holders of ``approval:decide``: requests with an approval step assigned to
  them, and requests raised by employees of departments for which they are the
  configured department approver (including the documented fallback rows).
A request outside that scope is answered with 404 (decision L2).
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import ColumnElement, exists, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.permissions import Permission, permissions_for
from app.models import (
    ApprovalStep,
    DepartmentApprover,
    Employee,
    GoodsReceipt,
    InventoryBalance,
    PurchaseOrder,
    PurchaseRequest,
    RawMaterial,
    Vendor,
)
from app.models.procurement import PR_OPEN_STATUSES
from app.schemas.common import MAX_PAGE, Page, Ref
from app.schemas.procurement import (
    ApprovalStepOut,
    AssignedApproval,
    GoodsReceiptOut,
    MaterialInbound,
    PendingPurchaseOrdersReport,
    PurchaseOrderDetail,
    PurchaseOrderOut,
    PurchaseRequestActions,
    PurchaseRequestDetail,
    PurchaseRequestOut,
)
from app.services.access import (
    commercial,
    commercial_restrictions,
    not_found,
    out_of_scope,
    require,
)
from app.services.auth import AuthContext
from app.services.commands import BusinessError
from app.services.inventory import OPEN_PO_STATUSES, ZERO

PR_VALUE_FIELDS = ["unit_cost_aed", "total_value_aed"]
PO_VALUE_FIELDS = ["unit_cost_aed", "total_value_aed"]
IMPORTED_STEP_NOTE = (
    "Imported from the source Approval_Log. Before an approval the imported history, the "
    "required stages and the approver's current eligibility are validated; earlier decisions are "
    "not replayed (decision D6).")
APPLICATION_STEP_NOTE = "Approver eligibility is re-checked when the decision is submitted."
UNKNOWN_RECEIPT_NOTE = (
    "Historical received quantity not recorded in the source workbook: the outstanding quantity "
    "is unknown and is not inferred. Further receipts stay blocked until an authorised "
    "reconciliation establishes it (decision D9).")
DERIVED_RECEIPT_NOTE = "Received quantity derived from the source status (Open = 0, Received = ordered)."


class _Lookups:
    """Small reference caches (master data is tiny; one query per table)."""

    def __init__(self, db: Session) -> None:
        self.emp = {e.employee_id: e for e in db.scalars(select(Employee))}
        self.vendor = {v.vendor_id: v for v in db.scalars(select(Vendor))}
        self.material = {m.material_id: m for m in db.scalars(select(RawMaterial))}

    def emp_ref(self, eid: str | None) -> Ref | None:
        if eid is None:
            return None
        e = self.emp.get(eid)
        return Ref(id=eid, name=e.full_name if e else eid, status=e.status if e else None)

    def vendor_ref(self, vid: str) -> Ref:
        v = self.vendor.get(vid)
        return Ref(id=vid, name=v.name if v else vid, status=v.status if v else None)

    def material_ref(self, mid: str) -> Ref:
        m = self.material.get(mid)
        return Ref(id=mid, name=m.name if m else mid)


# ---- purchase requests -------------------------------------------------------------------

def _can_read_approver_scope(ctx: AuthContext) -> bool:
    """Read-only PR visibility for assigned/department approvers.

    An agent context strips ``approval:decide`` so it can never execute a decision,
    but an approver asking the assistant for the status of a PR assigned to them
    may still read it (``_actions`` still disables every write action for agents).
    """
    if ctx.has(Permission.APPROVAL_DECIDE):
        return True
    return ctx.actor_type == "agent_tool" and Permission.APPROVAL_DECIDE in permissions_for(ctx.role)


def _approver_departments(db: Session, ctx: AuthContext) -> set[str]:
    if not _can_read_approver_scope(ctx):
        return set()
    return set(db.scalars(select(DepartmentApprover.department_code)
                          .where(DepartmentApprover.approver_employee_id == ctx.employee_id)))


def pr_scope_clause(ctx: AuthContext) -> ColumnElement[bool] | None:
    """SQL predicate limiting purchase requests to the caller's scope (None = all)."""
    if ctx.has(Permission.PR_READ_ALL):
        return None
    me = ctx.employee_id
    conds: list[ColumnElement[bool]] = [PurchaseRequest.requester_id == me]
    if _can_read_approver_scope(ctx):
        conds.append(exists().where(ApprovalStep.pr_id == PurchaseRequest.pr_id,
                                    ApprovalStep.approver_id == me))
        requester_dept = (select(Employee.department_code)
                          .where(Employee.employee_id == PurchaseRequest.requester_id)
                          .scalar_subquery())
        conds.append(requester_dept.in_(
            select(DepartmentApprover.department_code)
            .where(DepartmentApprover.approver_employee_id == me)))
    return or_(*conds)


def _access_basis(ctx: AuthContext, pr: PurchaseRequest, steps: list[ApprovalStep],
                  lk: _Lookups, approver_depts: set[str]) -> list[str]:
    basis = []
    if pr.requester_id == ctx.employee_id:
        basis.append("owner")
    if _can_read_approver_scope(ctx):
        if any(s.approver_id == ctx.employee_id for s in steps):
            basis.append("assigned_approver")
        req = lk.emp.get(pr.requester_id)
        if req is not None and req.department_code in approver_depts:
            basis.append("department_approver")
    if ctx.has(Permission.PR_READ_ALL):
        basis.append("read_all")
    return basis


def _steps_by_pr(db: Session, pr_ids: list[str]) -> dict[str, list[ApprovalStep]]:
    out: dict[str, list[ApprovalStep]] = {p: [] for p in pr_ids}
    for s in db.scalars(select(ApprovalStep).where(ApprovalStep.pr_id.in_(pr_ids))
                        .order_by(ApprovalStep.pr_id, ApprovalStep.sequence)):
        out[s.pr_id].append(s)
    return out


# User-typed text may state amounts, so it is filtered like the values (D5).
PR_TEXT_FIELDS = ["notes", "approval_steps.comment", "status_reason"]
WITHHELD_CANCEL_REASON = "Cancelled (reason withheld for your role)"


def _status_reason(ctx: AuthContext, pr: PurchaseRequest) -> str | None:
    """Only a cancellation reason is user-typed; the other reasons are generated."""
    if pr.status == "Cancelled" and pr.status_reason and not ctx.has(Permission.COMMERCIAL_READ):
        return WITHHELD_CANCEL_REASON
    return pr.status_reason


def _pr_out(ctx: AuthContext, pr: PurchaseRequest, steps: list[ApprovalStep], lk: _Lookups,
            approver_depts: set[str]) -> dict:
    pending = next((s for s in steps if s.status == "Pending"), None)
    req = lk.emp.get(pr.requester_id)
    return dict(
        pr_id=pr.pr_id, request_date=pr.request_date, requester=lk.emp_ref(pr.requester_id),
        requester_department=req.department_code if req else "",
        vendor=lk.vendor_ref(pr.vendor_id), material=lk.material_ref(pr.material_id),
        quantity=pr.quantity, unit=pr.unit, unit_cost_aed=commercial(ctx, pr.unit_cost_aed),
        total_value_aed=commercial(ctx, pr.total_value_aed), status=pr.status,
        is_open=pr.status in PR_OPEN_STATUSES, status_reason=_status_reason(ctx, pr),
        current_stage=pending.approval_level if pending else None,
        current_approver=lk.emp_ref(pending.approver_id) if pending else None,
        priority=pr.priority, source_channel=pr.source_channel, record_source=pr.record_source,
        access_basis=_access_basis(ctx, pr, steps, lk, approver_depts))


def list_purchase_requests(db: Session, ctx: AuthContext, *, status: str | None = None,
                           open_only: bool = False, mine: bool = False, limit: int = 100,
                           offset: int = 0) -> Page[PurchaseRequestOut]:
    stmt = select(PurchaseRequest)
    scope = pr_scope_clause(ctx)
    if scope is not None:
        stmt = stmt.where(scope)
    if mine:
        stmt = stmt.where(PurchaseRequest.requester_id == ctx.employee_id)
    if status:
        stmt = stmt.where(PurchaseRequest.status == status)
    if open_only:
        stmt = stmt.where(PurchaseRequest.status.in_(PR_OPEN_STATUSES))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    limit = min(limit, MAX_PAGE)
    prs = db.scalars(stmt.order_by(PurchaseRequest.request_date.desc(), PurchaseRequest.pr_id.desc())
                     .limit(limit).offset(offset)).all()
    lk, depts = _Lookups(db), _approver_departments(db, ctx)
    steps = _steps_by_pr(db, [p.pr_id for p in prs])
    return Page[PurchaseRequestOut](
        items=[PurchaseRequestOut(**_pr_out(ctx, p, steps[p.pr_id], lk, depts)) for p in prs],
        total=total, limit=limit, offset=offset,
        restricted_fields=commercial_restrictions(ctx, PR_VALUE_FIELDS))


def pr_is_visible(db: Session, ctx: AuthContext, pr_id: str) -> bool:
    stmt = select(func.count()).select_from(PurchaseRequest).where(PurchaseRequest.pr_id == pr_id)
    scope = pr_scope_clause(ctx)
    return bool(db.scalar(stmt if scope is None else stmt.where(scope)))


def ensure_owner(db: Session, ctx: AuthContext, pr_id: str) -> None:
    """For commands: only the requester. Out of scope answers like a missing record."""
    owner = db.scalar(select(PurchaseRequest.requester_id)
                      .where(PurchaseRequest.pr_id == pr_id))
    if owner == ctx.employee_id:
        return
    if owner is None or not pr_is_visible(db, ctx, pr_id):
        raise BusinessError("NOT_FOUND", f"No purchase request found with id {pr_id!r}",
                            status_code=404, audit_action="authz.resource_out_of_scope",
                            entity_type="purchase_request", entity_id=pr_id)
    raise BusinessError("NOT_REQUEST_OWNER", "Only the requester may do this", status_code=403,
                        audit_action="authz.permission_denied",
                        entity_type="purchase_request", entity_id=pr_id)


def _actions(db: Session, ctx: AuthContext, pr: PurchaseRequest,
             steps: list[ApprovalStep]) -> PurchaseRequestActions:
    from app.services import approvals, routing

    human = ctx.actor_type == "human"
    is_open = pr.status in PR_OPEN_STATUSES
    pending = next((s for s in steps if s.status == "Pending"), None)
    decidable = None
    if (pending and is_open and human and ctx.has(Permission.APPROVAL_DECIDE)
            and pending.approver_id == ctx.employee_id
            and routing.ineligibility(db, ctx.employee_id, pending.approval_level,
                                      pr.requester_id) is None):
        decidable = pending.step_id
    return PurchaseRequestActions(
        can_cancel=bool(is_open and human and ctx.has(Permission.PR_CREATE)
                        and pr.requester_id == ctx.employee_id),
        decidable_step_id=decidable,
        approval_blockers=approvals.approval_blockers(db, pr, steps) if pending and is_open else [])


def _visible_pr(db: Session, ctx: AuthContext, pr_id: str) -> PurchaseRequest:
    pr = db.get(PurchaseRequest, pr_id)
    if pr is None:
        raise not_found("purchase_request", pr_id)
    scope = pr_scope_clause(ctx)
    if scope is not None and not db.scalar(
            select(func.count()).select_from(PurchaseRequest)
            .where(PurchaseRequest.pr_id == pr_id, scope)):
        raise out_of_scope(db, ctx, entity_type="purchase_request", entity_id=pr_id)
    return pr


def get_purchase_request(db: Session, ctx: AuthContext, pr_id: str) -> PurchaseRequestDetail:
    pr = _visible_pr(db, ctx, pr_id)
    lk, depts = _Lookups(db), _approver_departments(db, ctx)
    steps = _steps_by_pr(db, [pr_id])[pr_id]
    po_id = None
    if ctx.has(Permission.PURCHASE_ORDER_READ):
        po_id = db.scalar(select(PurchaseOrder.po_id)
                          .where(PurchaseOrder.purchase_request_id == pr_id))
    return PurchaseRequestDetail(
        **_pr_out(ctx, pr, steps, lk, depts), notes=commercial(ctx, pr.notes),
        purchase_order_id=po_id,
        version=pr.version, actions=_actions(db, ctx, pr, steps),
        approval_steps=[ApprovalStepOut(
            step_id=s.step_id, sequence=s.sequence, approval_level=s.approval_level,
            approver=lk.emp_ref(s.approver_id),
            status=s.status, decided_at=s.decided_at, source_decision_date=s.source_decision_date,
            comment=commercial(ctx, s.comment), blocked_reason=s.blocked_reason,
            record_source=s.record_source)
            for s in steps],
        restricted_fields=commercial_restrictions(ctx, PR_VALUE_FIELDS + PR_TEXT_FIELDS))


def assigned_approvals(db: Session, ctx: AuthContext) -> list[AssignedApproval]:
    """Pending approval steps assigned to the caller."""
    from app.services import approvals

    require(db, ctx, Permission.APPROVAL_DECIDE, resource="approvals.assigned")
    rows = db.execute(
        select(ApprovalStep, PurchaseRequest)
        .join(PurchaseRequest, PurchaseRequest.pr_id == ApprovalStep.pr_id)
        .where(ApprovalStep.approver_id == ctx.employee_id, ApprovalStep.status == "Pending")
        .order_by(PurchaseRequest.request_date, ApprovalStep.pr_id, ApprovalStep.sequence)).all()
    lk, depts = _Lookups(db), _approver_departments(db, ctx)
    steps = _steps_by_pr(db, [pr.pr_id for _, pr in rows])
    out = []
    for step, pr in rows:
        imported = step.record_source != "application"
        out.append(AssignedApproval(
            pr_id=pr.pr_id, sequence=step.sequence, approval_level=step.approval_level,
            step_status=step.status,
            request=PurchaseRequestOut(**_pr_out(ctx, pr, steps[pr.pr_id], lk, depts)),
            imported=imported,
            eligibility_note=IMPORTED_STEP_NOTE if imported else APPLICATION_STEP_NOTE,
            step_id=step.step_id, pr_version=pr.version,
            approval_blockers=approvals.approval_blockers(db, pr, steps[pr.pr_id])))
    return out


# ---- purchase orders ---------------------------------------------------------------------

def _po_out(ctx: AuthContext, po: PurchaseOrder, lk: _Lookups, as_of: date) -> dict:
    is_open = po.status in OPEN_PO_STATUSES
    outstanding = (max(po.quantity - po.quantity_received, ZERO)
                   if po.quantity_received is not None else None)
    overdue = None
    days = None
    if po.expected_delivery is not None:
        overdue = is_open and po.expected_delivery < as_of
        days = (as_of - po.expected_delivery).days if overdue else None
    note = (UNKNOWN_RECEIPT_NOTE if po.quantity_received_basis == "not_recorded_in_source"
            else DERIVED_RECEIPT_NOTE if po.quantity_received_basis == "derived_from_status"
            else None)
    return dict(
        po_id=po.po_id, po_date=po.po_date, purchase_request_id=po.purchase_request_id,
        vendor=lk.vendor_ref(po.vendor_id), material=lk.material_ref(po.material_id),
        quantity=po.quantity, unit=po.unit, unit_cost_aed=commercial(ctx, po.unit_cost_aed),
        total_value_aed=commercial(ctx, po.total_value_aed),
        quantity_received=po.quantity_received, quantity_received_basis=po.quantity_received_basis,
        outstanding_quantity=outstanding, outstanding_known=outstanding is not None,
        status=po.status, is_open=is_open, expected_delivery=po.expected_delivery,
        overdue=overdue, days_overdue=days, created_by=lk.emp_ref(po.created_by),
        record_source=po.record_source, receipt_note=note)


def _po_query(*, as_of: date, status: str | None, open_only: bool, overdue_only: bool,
              vendor_id: str | None, material_id: str | None):  # type: ignore[no-untyped-def]
    stmt = select(PurchaseOrder)
    if status:
        stmt = stmt.where(PurchaseOrder.status == status)
    if open_only or overdue_only:
        stmt = stmt.where(PurchaseOrder.status.in_(OPEN_PO_STATUSES))
    if overdue_only:
        stmt = stmt.where(PurchaseOrder.expected_delivery < as_of)
    if vendor_id:
        stmt = stmt.where(PurchaseOrder.vendor_id == vendor_id)
    if material_id:
        stmt = stmt.where(PurchaseOrder.material_id == material_id)
    return stmt


def list_purchase_orders(db: Session, ctx: AuthContext, *, as_of: date, status: str | None = None,
                         open_only: bool = False, overdue_only: bool = False,
                         vendor_id: str | None = None, material_id: str | None = None,
                         limit: int = 100, offset: int = 0) -> Page[PurchaseOrderOut]:
    require(db, ctx, Permission.PURCHASE_ORDER_READ, resource="purchase_orders")
    stmt = _po_query(as_of=as_of, status=status, open_only=open_only, overdue_only=overdue_only,
                     vendor_id=vendor_id, material_id=material_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    limit = min(limit, MAX_PAGE)
    pos = db.scalars(stmt.order_by(PurchaseOrder.po_date.desc(), PurchaseOrder.po_id.desc())
                     .limit(limit).offset(offset)).all()
    lk = _Lookups(db)
    return Page[PurchaseOrderOut](
        items=[PurchaseOrderOut(**_po_out(ctx, p, lk, as_of)) for p in pos], total=total,
        limit=limit, offset=offset, restricted_fields=commercial_restrictions(ctx, PO_VALUE_FIELDS))


def get_purchase_order(db: Session, ctx: AuthContext, po_id: str, *, as_of: date) -> PurchaseOrderDetail:
    require(db, ctx, Permission.PURCHASE_ORDER_READ, resource="purchase_order")
    po = db.get(PurchaseOrder, po_id)
    if po is None:
        raise not_found("purchase_order", po_id)
    from app.services import receiving

    lk = _Lookups(db)
    warehouses = dict(db.execute(select(InventoryBalance.inventory_id,
                                        InventoryBalance.warehouse)).all())
    receipts = db.scalars(select(GoodsReceipt).where(GoodsReceipt.po_id == po_id)
                          .order_by(GoodsReceipt.received_at, GoodsReceipt.receipt_id)).all()
    return PurchaseOrderDetail(
        **_po_out(ctx, po, lk, as_of),
        receiving=receiving.receiving_info(db, ctx, po,
                                           get_settings().receiving_department_set),
        goods_receipts=[GoodsReceiptOut(receipt_id=r.receipt_id, inventory_id=r.inventory_id,
                                        warehouse=warehouses.get(r.inventory_id, ""),
                                        quantity=r.quantity,
                                        received_by=lk.emp_ref(r.received_by) or Ref(id="", name=""),
                                        received_at=r.received_at,
                                        notes=commercial(ctx, r.notes))
                        for r in receipts],
        restricted_fields=commercial_restrictions(
            ctx, PO_VALUE_FIELDS + ["goods_receipts.notes"]))


def pending_purchase_orders(db: Session, ctx: AuthContext, *,
                            as_of: date) -> PendingPurchaseOrdersReport:
    require(db, ctx, Permission.PURCHASE_ORDER_READ, resource="reports.pending_purchase_orders")
    lk = _Lookups(db)
    stmt = _po_query(as_of=as_of, status=None, open_only=True, overdue_only=False, vendor_id=None,
                     material_id=None)
    orders = [PurchaseOrderOut(**_po_out(ctx, p, lk, as_of)) for p in db.scalars(
        stmt.order_by(PurchaseOrder.expected_delivery.nulls_last(), PurchaseOrder.po_id))]
    by_mat: dict[str, MaterialInbound] = {}
    for po in orders:
        m = lk.material.get(po.material.id)
        unit = m.unit if m else po.unit
        entry = by_mat.setdefault(po.material.id, MaterialInbound(
            material=po.material, unit=unit, known_outstanding_quantity=ZERO,
            unknown_outstanding_po_ids=[]))
        if po.outstanding_known and po.unit == unit:
            entry.known_outstanding_quantity += po.outstanding_quantity or ZERO
        else:
            entry.unknown_outstanding_po_ids.append(po.po_id)
    return PendingPurchaseOrdersReport(
        as_of=as_of, open_count=sum(1 for p in orders if p.status == "Open"),
        partially_received_count=sum(1 for p in orders if p.status == "Partially Received"),
        overdue_count=sum(1 for p in orders if p.overdue),
        unknown_outstanding_count=sum(1 for p in orders if not p.outstanding_known),
        inbound_by_material=sorted(by_mat.values(), key=lambda x: x.material.id),
        orders=orders, restricted_fields=commercial_restrictions(ctx, PO_VALUE_FIELDS),
        definition="Pending = status Open or Partially Received. Overdue = pending and expected "
                   "delivery before the business date (Asia/Dubai). Unknown received quantities "
                   "are never treated as zero.")
