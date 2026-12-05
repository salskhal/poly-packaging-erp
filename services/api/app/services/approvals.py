"""Sequential approval decisions and purchase-order creation.

Only the signed-in, currently eligible approver assigned to the active step may
decide. The final approval creates the purchase order in the same transaction;
there is no other way for the application to create one.

Imported in-flight requests (decision D6) go through the same checks: their
recorded history is validated before an approval may advance them, past
decisions are never replayed and historical values are never rewritten.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Permission
from app.models import ApprovalStep, Employee, PurchaseOrder, PurchaseRequest, RawMaterial, Vendor
from app.schemas.common import Ref
from app.schemas.workflow import DecisionInput, DecisionResult, Issue
from app.services import audit, routing
from app.services.access import not_found
from app.services.auth import AuthContext
from app.services.commands import BusinessError, BusinessTime, check_actor, run_command
from app.services.notifications import administrators, notify
from app.services.numbering import next_number
from app.services.procurement import pr_is_visible

RESOURCE = "approvals.decide"


def history_problems(db: Session, pr: PurchaseRequest, steps: list[ApprovalStep], *,
                     today: date | None = None) -> list[str]:
    """Why the recorded chain of an open request cannot be relied on."""
    if not steps:
        return ["No approval steps are recorded."]
    problems: list[str] = []
    if [s.sequence for s in steps] != list(range(1, len(steps) + 1)):
        problems.append("Approval step numbering has gaps or does not start at 1.")
    order = [routing.level_order(s.approval_level) for s in steps]
    if order != sorted(set(order)):
        problems.append("Approval levels are repeated or out of order.")
    pending = [s for s in steps if s.status == "Pending"]
    if len(pending) != 1:
        return problems + ["Exactly one approval step must be pending."]
    current = pending[0]
    if pr.status != routing.LEVEL_STATUS[current.approval_level]:
        problems.append(f"Request status {pr.status!r} does not match the pending "
                        f"{current.approval_level} step.")
    earlier = [s for s in steps if s.sequence < current.sequence]
    if any(s.status != "Approved" for s in earlier):
        problems.append("A stage before the pending one is not approved.")
    if any(s.status != "Waiting" for s in steps if s.sequence > current.sequence):
        problems.append("A stage after the pending one has already been actioned.")
    have = {s.approval_level for s in steps}
    for level in routing.required_levels(db, pr.total_value_aed):
        if level not in have and routing.level_order(level) < routing.level_order(
                current.approval_level):
            problems.append(f"The required {level} approval is missing before the current stage.")
    seen: list[str] = []
    previous = pr.request_date
    for s in earlier:
        if s.approver_id is None or s.approver_id == pr.requester_id or s.approver_id in seen:
            problems.append(f"Stage {s.sequence}: the recorded approver is missing, is the "
                            "requester or appears twice.")
            continue
        seen.append(s.approver_id)
        # One day of tolerance: decided_at is UTC, request_date is the Dubai date.
        decided = s.decided_at.date() if s.decided_at else s.source_decision_date
        if decided is None or decided < previous - timedelta(days=1):
            problems.append(f"Stage {s.sequence}: the decision date is missing or precedes the "
                            "request or an earlier stage.")
        elif today is not None and decided > today:
            problems.append(f"Stage {s.sequence}: the decision date is in the future.")
        else:
            previous = max(previous, decided)
        if s.record_source != "application" and s.decided_at is None:
            emp = db.get(Employee, s.approver_id)
            if emp is None or emp.app_role != routing.LEVEL_ROLE[s.approval_level]:
                problems.append(f"Stage {s.sequence}: the imported approver does not hold the "
                                f"{routing.LEVEL_ROLE[s.approval_level]} role.")
            if s.source_decision not in (None, "Approved"):
                problems.append(f"Stage {s.sequence}: the imported source decision "
                                f"{s.source_decision!r} contradicts the status.")
    # Undecided imported stages must not carry a recorded source decision. (The source
    # log dates its pending rows too, so a date alone is not a decision.)
    for s in steps:
        if (s.sequence >= current.sequence and s.record_source != "application"
                and s.source_decision not in (None, "Pending")):
            problems.append(f"Stage {s.sequence}: the imported source record shows a decision "
                            "although the stage is not decided.")
    return problems


def approval_blockers(db: Session, pr: PurchaseRequest, steps: list[ApprovalStep], *,
                      lock: bool = False, today: date | None = None) -> list[Issue]:
    """Business reasons an approval (a step towards a commitment) must be refused.
    Rejection stays possible."""
    out: list[Issue] = []
    problems = history_problems(db, pr, steps, today=today)
    if problems:
        code = ("IMPORTED_HISTORY_INVALID" if pr.record_source != "application"
                else "WORKFLOW_INCONSISTENT")
        out.append(Issue(code=code, message=" ".join(problems)))
    vendor = db.get(Vendor, pr.vendor_id, populate_existing=True,
                    with_for_update={"read": True} if lock else None)
    if vendor is None or vendor.status != "Active":
        out.append(Issue(code="VENDOR_INACTIVE", message=(
            f"BR04: vendor {pr.vendor_id} is {vendor.status if vendor else 'missing'}; the "
            "request cannot be approved. It can be rejected or cancelled.")))
    material = db.get(RawMaterial, pr.material_id, populate_existing=True)
    if material is None or material.unit != pr.unit:
        out.append(Issue(code="UNIT_MISMATCH",
                         message="The request unit does not match the material's unit."))
    pending = next((s for s in steps if s.status == "Pending"), None)
    if pending is not None:
        why = (routing.ineligibility(db, pending.approver_id, pending.approval_level,
                                     pr.requester_id)
               if pending.approver_id else "no approver is assigned")
        if why:
            out.append(Issue(code="APPROVER_NOT_ELIGIBLE", message=(
                f"The assigned approver can no longer decide this stage: {why}. An "
                "administrator must correct the configuration.")))
    return out


def _check_assignment(db: Session, ctx: AuthContext, step_id: int, *,
                      lock: bool) -> ApprovalStep:
    missing = f"No approval step found with id '{step_id}'"
    step = db.get(ApprovalStep, step_id, populate_existing=True)
    if step is None:
        raise BusinessError("NOT_FOUND", missing, status_code=404,
                            audit_action="authz.resource_out_of_scope")
    if step.approver_id != ctx.employee_id:
        if not pr_is_visible(db, ctx, step.pr_id):  # do not confirm that it exists
            raise BusinessError("NOT_FOUND", missing, status_code=404,
                                audit_action="authz.resource_out_of_scope",
                                entity_type="purchase_request", entity_id=step.pr_id)
        raise BusinessError("NOT_ASSIGNED_APPROVER",
                            "You are not the assigned approver of this step", status_code=403,
                            audit_action="authz.permission_denied",
                            audit_details={"step_id": step_id},
                            entity_type="purchase_request", entity_id=step.pr_id)
    requester_id = db.scalar(select(PurchaseRequest.requester_id)
                             .where(PurchaseRequest.pr_id == step.pr_id)) or ""
    why = routing.ineligibility(db, ctx.employee_id, step.approval_level, requester_id, lock=lock)
    if why:
        code = "SELF_APPROVAL" if requester_id == ctx.employee_id else "APPROVER_NOT_ELIGIBLE"
        raise BusinessError(code, f"You may not decide this step: {why}", status_code=403,
                            audit_action="authz.permission_denied",
                            audit_details={"step_id": step_id},
                            entity_type="purchase_request", entity_id=step.pr_id)
    return step


def _create_purchase_order(db: Session, ctx: AuthContext, pr: PurchaseRequest,
                           steps: list[ApprovalStep], time: BusinessTime) -> PurchaseOrder:
    """Private: reachable only from a completed approval chain."""
    approved = {s.approval_level for s in steps if s.status == "Approved"}
    required = set(routing.required_levels(db, pr.total_value_aed))
    if not required or not required <= approved or any(s.status != "Approved" for s in steps):
        raise BusinessError("APPROVALS_INCOMPLETE", "Not every required approval is complete",
                            entity_type="purchase_request", entity_id=pr.pr_id)
    vendor = db.get(Vendor, pr.vendor_id)
    assert vendor is not None
    lead = vendor.lead_time_days
    po = PurchaseOrder(
        po_id=next_number(db, "PO", time.today), po_date=time.today, purchase_request_id=pr.pr_id,
        vendor_id=pr.vendor_id, material_id=pr.material_id, quantity=pr.quantity, unit=pr.unit,
        unit_cost_aed=pr.unit_cost_aed,  # null for imported requests: not invented
        total_value_aed=pr.total_value_aed, quantity_received=0,
        quantity_received_basis="goods_receipts", status="Open",
        # Documented rule: order date plus the vendor's recorded lead time.
        expected_delivery=time.today + timedelta(days=lead) if lead is not None else None,
        created_by=ctx.employee_id, version=1, record_source="application",
        created_at=time.now, updated_at=time.now)
    db.add(po)
    db.flush()
    audit.record(db, action="purchase_order.created", outcome="success",
                 actor_employee_id=ctx.employee_id, actor_type="system",
                 entity_type="purchase_order", entity_id=po.po_id,
                 details={"pr_id": pr.pr_id, "material_id": po.material_id,
                          "vendor_id": po.vendor_id, "quantity": str(po.quantity),
                          "unit": po.unit, "total_value_aed": str(po.total_value_aed)})
    return po


def decide(db: Session, ctx: AuthContext, step_id: int, data: DecisionInput, *, key: str | None,
           time: BusinessTime, ttl_hours: int) -> tuple[DecisionResult, bool]:

    def authorize() -> None:
        check_actor(db, ctx, Permission.APPROVAL_DECIDE, resource=RESOURCE, human_only=True)
        _check_assignment(db, ctx, step_id, lock=False)

    def execute() -> DecisionResult:
        pr_id = db.scalar(select(ApprovalStep.pr_id).where(ApprovalStep.step_id == step_id))
        # Lock order: request, its steps, then reference rows. Concurrent
        # decisions on one request queue on the first lock.
        pr = db.get(PurchaseRequest, pr_id, with_for_update=True, populate_existing=True)
        if pr is None:
            raise not_found("purchase_request", str(pr_id))
        steps = list(db.scalars(select(ApprovalStep).where(ApprovalStep.pr_id == pr.pr_id)
                                .order_by(ApprovalStep.sequence).with_for_update()
                                .execution_options(populate_existing=True)))
        check_actor(db, ctx, Permission.APPROVAL_DECIDE, resource=RESOURCE, human_only=True,
                    lock=True)
        step = _check_assignment(db, ctx, step_id, lock=True)

        def refuse(code: str, message: str, status: int = 409,
                   details: object = None) -> BusinessError:
            return BusinessError(code, message, status_code=status, details=details,
                                 entity_type="purchase_request", entity_id=pr.pr_id,
                                 audit_action="approval.refused",
                                 audit_details={"step_id": step_id, "decision": data.decision})

        if step.status != "Pending" or pr.status != routing.LEVEL_STATUS[step.approval_level]:
            raise refuse("INVALID_STATE", f"This step is {step.status} and the request is "
                                          f"{pr.status}; there is nothing to decide")
        if pr.version != data.expected_version:
            raise refuse("STALE_VERSION", "The request changed since you loaded it; reload")
        if data.decision == "reject" and not data.comment:
            raise refuse("COMMENT_REQUIRED", "A rejection needs a reason", 422)
        if data.decision == "approve":
            blockers = approval_blockers(db, pr, steps, lock=True, today=time.today)
            if blockers:
                raise refuse(blockers[0].code, blockers[0].message,
                             details={"issues": [b.model_dump() for b in blockers]})
            if any(s.status != "Approved" for s in steps if s.sequence < step.sequence):
                raise refuse("INVALID_STATE", "An earlier approval stage is not complete")
            if ctx.employee_id in [s.approver_id for s in steps if s.sequence < step.sequence]:
                raise refuse("APPROVER_NOT_ELIGIBLE", "You already approved an earlier stage", 403)

        elif any(s.status != "Approved" for s in steps if s.sequence < step.sequence):
            raise refuse("INVALID_STATE", "An earlier approval stage is not complete")

        imported = step.record_source != "application"
        step.status = "Approved" if data.decision == "approve" else "Rejected"
        step.decided_at, step.comment = time.now, data.comment or None
        step.version += 1
        audit.record(db, action=f"approval.{step.status.lower()}", outcome="success",
                     actor_employee_id=ctx.employee_id, actor_type=ctx.actor_type,
                     entity_type="purchase_request", entity_id=pr.pr_id,
                     details={"step_id": step.step_id, "sequence": step.sequence,
                              "level": step.approval_level, "imported_step": imported,
                              "comment": data.comment})
        status_from = pr.status
        po = None
        next_step = None
        blocked_reason = None
        if data.decision == "reject":
            for s in steps:
                if s.status in ("Waiting", "Blocked"):
                    s.status, s.version = "Cancelled", s.version + 1
            pr.status = "Rejected"
            pr.status_reason = f"Rejected at the {routing.LEVEL_LABEL[step.approval_level]} stage"
            audit.record(db, action="purchase_request.rejected", outcome="success",
                         actor_employee_id=ctx.employee_id, actor_type=ctx.actor_type,
                         entity_type="purchase_request", entity_id=pr.pr_id,
                         details={"status_from": status_from, "status_to": pr.status})
            notify(db, [pr.requester_id], kind="REQUEST_REJECTED",
                   title=f"{pr.pr_id} was rejected",
                   body=f"{pr.status_reason}. Open the request to read the reason.",
                   entity_type="purchase_request", entity_id=pr.pr_id, time=time)
        else:
            requester = db.get(Employee, pr.requester_id)
            assert requester is not None
            approved = [s.approver_id or "" for s in steps if s.status == "Approved"]
            # Required stages the recorded chain does not yet contain are added, never skipped.
            have = {s.approval_level for s in steps}
            for level in routing.required_levels(db, pr.total_value_aed):
                if level in have:
                    continue
                stage = routing.resolve_stage(db, level, requester, already_approved=approved,
                                              lock=True)
                # Keep level order: later waiting stages move down to make room.
                at = next((i for i, s in enumerate(steps)
                           if s.sequence > step.sequence and routing.level_order(s.approval_level)
                           > routing.level_order(level)), len(steps))
                position = steps[at].sequence if at < len(steps) else steps[-1].sequence + 1
                for later in reversed(steps[at:]):
                    later.sequence += 1
                    db.flush()
                extra = ApprovalStep(
                    pr_id=pr.pr_id, sequence=position, approval_level=level,
                    approver_id=stage.approver_id, status="Waiting", version=1,
                    blocked_reason=stage.blocked_reason, record_source="application")
                db.add(extra)
                steps.insert(at, extra)
                db.flush()
            next_step = next((s for s in steps
                              if s.sequence > step.sequence and s.status == "Waiting"), None)
            if next_step is not None:
                if next_step.approver_id is None:
                    blocked_reason = next_step.blocked_reason or "No approver is assigned"
                else:
                    why = routing.ineligibility(db, next_step.approver_id,
                                                next_step.approval_level, pr.requester_id,
                                                already_approved=approved, lock=True)
                    blocked_reason = (f"The assigned approver is no longer eligible: {why}"
                                      if why else None)
                next_step.version += 1
                if blocked_reason:
                    next_step.status, next_step.blocked_reason = "Blocked", blocked_reason
                    pr.status, pr.status_reason = "Approval Blocked", blocked_reason
                    audit.record(db, action="approval.blocked", outcome="success",
                                 actor_type="system", entity_type="purchase_request",
                                 entity_id=pr.pr_id,
                                 details={"sequence": next_step.sequence,
                                          "level": next_step.approval_level,
                                          "blocked_reason": blocked_reason})
                    notify(db, [*administrators(db), pr.requester_id], kind="APPROVAL_BLOCKED",
                           title=f"{pr.pr_id}: approval is blocked", body=blocked_reason,
                           entity_type="purchase_request", entity_id=pr.pr_id, time=time)
                else:
                    next_step.status = "Pending"
                    pr.status = routing.LEVEL_STATUS[next_step.approval_level]
                    pr.status_reason = None
                    audit.record(db, action="approval.activated", outcome="success",
                                 actor_type="system", entity_type="purchase_request",
                                 entity_id=pr.pr_id,
                                 details={"sequence": next_step.sequence,
                                          "level": next_step.approval_level,
                                          "approver_id": next_step.approver_id})
                    notify(db, [next_step.approver_id], kind="APPROVAL_REQUESTED",
                           title=f"{pr.pr_id} awaits your approval",
                           body="The previous approval stage is complete.",
                           entity_type="purchase_request", entity_id=pr.pr_id, time=time)
            else:
                db.flush()
                po = _create_purchase_order(db, ctx, pr, steps, time)
                pr.status, pr.status_reason = "Approved", None
                audit.record(db, action="purchase_request.approved", outcome="success",
                             actor_type="system", entity_type="purchase_request",
                             entity_id=pr.pr_id,
                             details={"status_from": status_from, "status_to": pr.status,
                                      "po_id": po.po_id})
                notify(db, [pr.requester_id], kind="REQUEST_APPROVED",
                       title=f"{pr.pr_id} approved: {po.po_id} created",
                       body="All required approvals are complete and the purchase order exists.",
                       entity_type="purchase_order", entity_id=po.po_id, time=time)
        pr.version += 1
        db.flush()
        nxt = (db.get(Employee, next_step.approver_id)
               if next_step is not None and next_step.status == "Pending" else None)
        return DecisionResult(
            pr_id=pr.pr_id, step_id=step.step_id, decision=data.decision, pr_status=pr.status,
            pr_version=pr.version,
            next_approver=Ref(id=nxt.employee_id, name=nxt.full_name) if nxt else None,
            blocked_reason=blocked_reason, purchase_order_id=po.po_id if po else None)

    return run_command(db, ctx, operation=f"approval.decide:{step_id}", key=key, payload=data,
                       result_type=DecisionResult, authorize=authorize, execute=execute,
                       time=time, ttl_hours=ttl_hours, entity_type="approval_step",
                       entity_id=str(step_id))
