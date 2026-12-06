"""Purchase request preview, submission and cancellation (BR01-BR04, BR06).

The requester is always the authenticated user. Value, unit cost, required
approval stages and approvers are computed from database records; nothing of
that kind is accepted from the client. ``preview`` commits nothing and
``submit`` revalidates everything inside the writing transaction. Both are the
boundary the M4 assistant will call.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.core.permissions import Permission
from app.models import ApprovalStep, Employee, PurchaseRequest, RawMaterial, Vendor
from app.models.procurement import PR_CHANNELS, PR_OPEN_STATUSES
from app.schemas.common import Ref
from app.schemas.workflow import (
    CancelInput,
    DuplicateMatch,
    Issue,
    MaterialAvailability,
    PlannedStage,
    PurchaseRequestInput,
    PurchaseRequestPreview,
    PurchaseRequestResult,
)
from app.services import audit, inventory, routing
from app.services.access import not_found, require
from app.services.auth import AuthContext
from app.services.commands import BusinessError, BusinessTime, check_actor, run_command
from app.services.notifications import administrators, notify
from app.services.numbering import next_number
from app.services.procurement import ensure_owner

DUPLICATE_WINDOW = timedelta(hours=24)
MAX_QUANTITY = Decimal("99999999999.999")  # NUMERIC(14,3)
MAX_TOTAL = Decimal("999999999999.99")  # NUMERIC(14,2)
CENT = Decimal("0.01")


@dataclass(frozen=True)
class ConfirmedTerms:
    """The financial and routing terms a person explicitly confirmed (assistant drafts).

    ``submit`` re-derives every value inside its writing transaction, with the
    material, vendor and approver rows locked. When terms are given, the request
    is written only if those locked values still equal what was confirmed, so a
    price, vendor-status or routing change between the confirmation check and the
    write can never produce a request on terms nobody approved.
    """

    unit_cost_aed: Decimal
    total_value_aed: Decimal
    vendor_id: str
    vendor_status: str
    stages: tuple[tuple[str, str | None], ...]  # (approval level, approver id)

    @classmethod
    def from_preview(cls, preview: PurchaseRequestPreview) -> ConfirmedTerms:
        if (preview.unit_cost_aed is None or preview.total_value_aed is None
                or preview.vendor is None or preview.vendor.status is None):
            raise ValueError("a confirmable preview carries cost, total and vendor status")
        return cls(
            unit_cost_aed=preview.unit_cost_aed, total_value_aed=preview.total_value_aed,
            vendor_id=preview.vendor.id, vendor_status=preview.vendor.status,
            stages=tuple((s.approval_level, s.approver.id if s.approver else None)
                         for s in preview.approval_stages))

    def differences(self, ev: _Evaluation) -> list[str]:
        assert ev.vendor is not None
        found = {
            "unit_cost_aed": ev.unit_cost, "total_value_aed": ev.total,
            "vendor_id": ev.vendor.vendor_id, "vendor_status": ev.vendor.status,
            "stages": tuple((s.level, s.approver_id) for s in ev.stages)}
        return [name for name, value in found.items() if getattr(self, name) != value]


def money(quantity: Decimal, unit_cost: Decimal) -> Decimal:
    return (quantity * unit_cost).quantize(CENT, rounding=ROUND_HALF_UP)


def quantity_issue(quantity: Decimal) -> str | None:
    if not quantity.is_finite() or quantity <= 0:
        return "Quantity must be greater than zero"
    if quantity > MAX_QUANTITY:
        return "Quantity is too large"
    if quantity != quantity.quantize(Decimal("0.001")):
        return "Quantity supports at most three decimal places"
    return None


# ---- BR06 -------------------------------------------------------------------------------

def find_duplicate(db: Session, requester_id: str, vendor_id: str, material_id: str,
                   quantity: Decimal, *, time: BusinessTime,
                   tz: ZoneInfo) -> DuplicateMatch | None:
    """Same requester, vendor, material and quantity that is either still open
    (prototype extension, D7) or submitted within the preceding 24 hours (BR06).

    Imported rows carry only a request date. No time is invented: such a row
    counts as inside the window if any part of that business day is."""
    since = time.now - DUPLICATE_WINDOW
    pr = PurchaseRequest
    rows = db.scalars(
        select(pr).where(
            pr.requester_id == requester_id, pr.vendor_id == vendor_id,
            pr.material_id == material_id, pr.quantity == quantity,
            or_(pr.status.in_(PR_OPEN_STATUSES), pr.submitted_at >= since,
                pr.submitted_at.is_(None) & (pr.request_date >= since.astimezone(tz).date())))
        .order_by(pr.request_date.desc(), pr.pr_id.desc())
        .execution_options(populate_existing=True)).all()
    if not rows:
        return None
    found = next((r for r in rows if r.status in PR_OPEN_STATUSES), rows[0])
    return DuplicateMatch(pr_id=found.pr_id, basis="open_request"
                          if found.status in PR_OPEN_STATUSES else "within_24_hours")


def _duplicate_lock(db: Session, requester_id: str, vendor_id: str, material_id: str,
                    quantity: Decimal) -> None:
    """Serialise submissions of the same business request across connections
    until commit, covering the 24-hour rule the partial index cannot express."""
    key = f"br06|{requester_id}|{vendor_id}|{material_id}|{format(quantity.normalize(), 'f')}"
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": key})


# ---- evaluation -------------------------------------------------------------------------

class _Evaluation:
    def __init__(self) -> None:
        self.issues: list[tuple[str, str, int]] = []  # code, message, HTTP status
        self.warnings: list[Issue] = []
        self.material: RawMaterial | None = None
        self.vendor: Vendor | None = None
        self.unit_cost: Decimal | None = None
        self.total: Decimal | None = None
        self.stages: list[routing.Stage] = []
        self.duplicate: DuplicateMatch | None = None


def _evaluate(db: Session, requester: Employee, data: PurchaseRequestInput, *,
              time: BusinessTime, tz: ZoneInfo, lock: bool) -> _Evaluation:
    ev = _Evaluation()

    def fail(code: str, message: str, status: int = 422) -> None:
        ev.issues.append((code, message, status))

    quantity_problem = quantity_issue(data.quantity)
    if quantity_problem:
        fail("INVALID_QUANTITY", quantity_problem)
    share = {"read": True} if lock else None
    ev.material = db.get(RawMaterial, data.material_id, populate_existing=True,
                         with_for_update=share)
    ev.vendor = db.get(Vendor, data.vendor_id, populate_existing=True, with_for_update=share)
    if ev.material is None:
        fail("MATERIAL_NOT_FOUND", f"No raw material with id {data.material_id!r}")
    if ev.vendor is None:
        fail("VENDOR_NOT_FOUND", f"No vendor with id {data.vendor_id!r}")
    elif ev.vendor.status != "Active":
        fail("VENDOR_INACTIVE", f"BR04: vendor {ev.vendor.vendor_id} ({ev.vendor.name}) is "
                                f"{ev.vendor.status}; no purchase request may use it.", 409)
    if ev.material is not None:
        if data.unit.upper() != ev.material.unit.upper():
            fail("UNIT_MISMATCH", f"{ev.material.material_id} is purchased in {ev.material.unit}, "
                                  f"not {data.unit}")
        ev.unit_cost = ev.material.unit_cost_aed
        if (ev.vendor is not None and ev.material.preferred_vendor_id
                and ev.material.preferred_vendor_id != ev.vendor.vendor_id):
            ev.warnings.append(Issue(code="NOT_PREFERRED_VENDOR", message=(
                f"{ev.vendor.vendor_id} is not the preferred vendor of "
                f"{ev.material.material_id} ({ev.material.preferred_vendor_id}). The unit cost "
                "is the material's recorded cost; the prototype holds no vendor price list.")))
        if not quantity_problem:
            total = money(data.quantity, ev.material.unit_cost_aed)
            if total <= 0 or total > MAX_TOTAL:
                fail("VALUE_OUT_OF_RANGE", "The computed request value is outside the supported "
                                           "range")
            else:
                ev.total = total
    if ev.total is not None:
        ev.stages = routing.plan(db, ev.total, requester, lock=lock)
        if not ev.stages:
            fail("NO_APPROVAL_POLICY", "No active approval policy covers this value", 409)
        for stage in ev.stages:
            if stage.approver_id is None:
                ev.warnings.append(Issue(code="APPROVAL_WOULD_BLOCK",
                                         message=stage.blocked_reason or ""))
    if ev.material is not None and ev.vendor is not None and not quantity_problem:
        if lock:
            _duplicate_lock(db, requester.employee_id, ev.vendor.vendor_id,
                            ev.material.material_id, data.quantity)
        ev.duplicate = find_duplicate(db, requester.employee_id, ev.vendor.vendor_id,
                                      ev.material.material_id, data.quantity, time=time, tz=tz)
        if ev.duplicate:
            why = ("is still open" if ev.duplicate.basis == "open_request"
                   else "was submitted within the last 24 hours")
            fail("DUPLICATE_SUSPECTED", f"BR06: your request {ev.duplicate.pr_id} with the same "
                                        f"vendor, material and quantity {why}.", 409)
    return ev


def _stage_out(db: Session, sequence: int, level: str, approver_id: str | None, status: str,
               reason: str | None) -> PlannedStage:
    emp = db.get(Employee, approver_id) if approver_id else None
    return PlannedStage(sequence=sequence, approval_level=level, status=status,
                        blocked_reason=reason,
                        approver=Ref(id=emp.employee_id, name=emp.full_name) if emp else None)


def preview(db: Session, ctx: AuthContext, data: PurchaseRequestInput, *, time: BusinessTime,
            tz: ZoneInfo) -> PurchaseRequestPreview:
    """Evaluate a draft. Stores nothing and takes no lasting locks."""
    require(db, ctx, Permission.PR_CREATE, resource="purchase_requests.preview")
    requester = db.get(Employee, ctx.employee_id, populate_existing=True)
    assert requester is not None
    ev = _evaluate(db, requester, data, time=time, tz=tz, lock=False)
    availability = None
    if ev.material is not None:
        pos = inventory.material_positions(db, ctx, as_of=time.today,
                                           material_ids=[ev.material.material_id])[0]
        availability = MaterialAvailability(
            unit=pos.unit, on_hand_quantity=pos.on_hand, reorder_level=pos.material_reorder_level,
            coverage_status=pos.coverage_status.value, explanation=pos.explanation)
    return PurchaseRequestPreview(
        can_submit=not ev.issues, issues=[Issue(code=c, message=m) for c, m, _ in ev.issues],
        warnings=ev.warnings,
        material=Ref(id=ev.material.material_id, name=ev.material.name) if ev.material else None,
        vendor=Ref(id=ev.vendor.vendor_id, name=ev.vendor.name, status=ev.vendor.status)
        if ev.vendor else None,
        quantity=data.quantity, unit=ev.material.unit if ev.material else data.unit,
        unit_cost_aed=ev.unit_cost, total_value_aed=ev.total,
        approval_stages=[_stage_out(db, i, s.level, s.approver_id,
                                    "Pending" if i == 1 and s.approver_id else "Waiting",
                                    s.blocked_reason) for i, s in enumerate(ev.stages, 1)],
        would_be_blocked=any(s.approver_id is None for s in ev.stages),
        duplicate=ev.duplicate, availability=availability)


def _result(db: Session, pr: PurchaseRequest,
            steps: list[ApprovalStep]) -> PurchaseRequestResult:
    return PurchaseRequestResult(
        pr_id=pr.pr_id, status=pr.status, status_reason=pr.status_reason, version=pr.version,
        quantity=pr.quantity, unit=pr.unit, unit_cost_aed=pr.unit_cost_aed,
        total_value_aed=pr.total_value_aed,
        approval_stages=[_stage_out(db, s.sequence, s.approval_level, s.approver_id, s.status,
                                    s.blocked_reason) for s in steps])


# ---- submission -------------------------------------------------------------------------

def submit(db: Session, ctx: AuthContext, data: PurchaseRequestInput, *, key: str | None,
           time: BusinessTime, tz: ZoneInfo, ttl_hours: int,
           channel: str = "web",
           confirmed_terms: ConfirmedTerms | None = None) -> tuple[PurchaseRequestResult, bool]:
    """``channel`` and the actor type come from the calling server code.
    ``confirmed_terms``: refuse (``CONFIRMED_TERMS_CHANGED``) unless the values
    computed under lock equal the terms the person confirmed."""
    if channel not in PR_CHANNELS or channel == "source_import":
        raise ValueError(f"unsupported initiation channel {channel!r}")
    resource = "purchase_requests.create"

    def authorize() -> None:
        check_actor(db, ctx, Permission.PR_CREATE, resource=resource)

    def execute() -> PurchaseRequestResult:
        requester = check_actor(db, ctx, Permission.PR_CREATE, resource=resource, lock=True)
        ev = _evaluate(db, requester, data, time=time, tz=tz, lock=True)
        if ev.issues:
            code, message, status = ev.issues[0]
            duplicate = ev.duplicate if code == "DUPLICATE_SUSPECTED" else None
            raise BusinessError(
                code, message, status_code=status,
                details={"issues": [{"code": c, "message": m} for c, m, _ in ev.issues],
                         **({"duplicate": ev.duplicate.model_dump()} if ev.duplicate else {})},
                audit_action="purchase_request.duplicate_prevented" if duplicate
                else "purchase_request.validation_failed",
                audit_details={
                    "codes": [c for c, _, _ in ev.issues], "material_id": data.material_id,
                    "vendor_id": data.vendor_id,
                    **({"existing_pr_id": duplicate.pr_id, "basis": duplicate.basis}
                       if duplicate else {})},
                entity_type="purchase_request",
                entity_id=duplicate.pr_id if duplicate else None)
        assert ev.material and ev.vendor and ev.total is not None and ev.unit_cost is not None
        if confirmed_terms is not None:
            changed = confirmed_terms.differences(ev)
            if changed:
                raise BusinessError(
                    "CONFIRMED_TERMS_CHANGED",
                    "The price, vendor status or approval routing changed after you confirmed "
                    "this draft. Nothing was submitted; prepare a fresh draft and review it.",
                    status_code=409, details={"changed": changed},
                    audit_action="purchase_request.confirmed_terms_changed",
                    audit_details={"changed": changed, "material_id": data.material_id,
                                   "vendor_id": data.vendor_id},
                    entity_type="purchase_request")
        blocked = [s for s in ev.stages if s.approver_id is None]
        status = "Approval Blocked" if blocked else routing.LEVEL_STATUS[ev.stages[0].level]
        reason = "; ".join(s.blocked_reason or "" for s in blocked) or None
        pr = PurchaseRequest(
            pr_id=next_number(db, "PR", time.today), request_date=time.today,
            submitted_at=time.now, requester_id=requester.employee_id,
            vendor_id=ev.vendor.vendor_id, material_id=ev.material.material_id,
            quantity=data.quantity, unit=ev.material.unit, unit_cost_aed=ev.unit_cost,
            total_value_aed=ev.total, status=status, status_reason=reason,
            priority=data.priority, notes=data.notes or None, source_channel=channel,
            created_by_actor_type=ctx.actor_type, version=1, record_source="application",
            created_at=time.now, updated_at=time.now)
        db.add(pr)
        db.flush()
        steps = []
        for i, s in enumerate(ev.stages, 1):
            step_status = ("Blocked" if s.approver_id is None
                           else "Pending" if i == 1 and not blocked else "Waiting")
            steps.append(ApprovalStep(
                pr_id=pr.pr_id, sequence=i, approval_level=s.level, approver_id=s.approver_id,
                status=step_status, blocked_reason=s.blocked_reason, version=1,
                record_source="application"))
        db.add_all(steps)
        db.flush()
        audit.record(db, action="purchase_request.created", outcome="success",
                     actor_employee_id=requester.employee_id, actor_type=ctx.actor_type,
                     on_behalf_of_employee_id=(
                         requester.employee_id if ctx.actor_type == "agent_tool" else None
                     ),
                     entity_type="purchase_request", entity_id=pr.pr_id,
                     details={"material_id": pr.material_id, "vendor_id": pr.vendor_id,
                              "quantity": str(pr.quantity), "unit": pr.unit,
                              "total_value_aed": str(pr.total_value_aed), "status": status,
                              "channel": channel})
        for step in steps:
            audit.record(db, action="approval.assigned" if step.approver_id else "approval.blocked",
                         outcome="success", actor_type="system", entity_type="purchase_request",
                         entity_id=pr.pr_id,
                         details={"sequence": step.sequence, "level": step.approval_level,
                                  "approver_id": step.approver_id,
                                  "blocked_reason": step.blocked_reason})
        if blocked:
            notify(db, [*administrators(db), requester.employee_id], kind="APPROVAL_BLOCKED",
                   title=f"{pr.pr_id}: approval is blocked", body=reason or "",
                   entity_type="purchase_request", entity_id=pr.pr_id, time=time)
        else:
            notify(db, [steps[0].approver_id], kind="APPROVAL_REQUESTED",
                   title=f"{pr.pr_id} awaits your approval",
                   body=f"{requester.full_name} requests {pr.quantity.normalize():f} {pr.unit} of "
                        f"{ev.material.name} from {ev.vendor.name}.",
                   entity_type="purchase_request", entity_id=pr.pr_id, time=time)
        db.flush()
        db.refresh(pr)
        return _result(db, pr, steps)

    return run_command(db, ctx, operation="purchase_request.create", key=key, payload=data,
                       result_type=PurchaseRequestResult, authorize=authorize, execute=execute,
                       time=time, ttl_hours=ttl_hours, entity_type="purchase_request")


# ---- cancellation (requester only) --------------------------------------------------------

def cancel(db: Session, ctx: AuthContext, pr_id: str, data: CancelInput, *, key: str | None,
           time: BusinessTime, ttl_hours: int) -> tuple[PurchaseRequestResult, bool]:
    """The requester withdraws their own open request. This is the way out of a
    blocked request, which otherwise keeps the BR06 open-duplicate rule active."""
    resource = "purchase_requests.cancel"

    def authorize() -> None:
        check_actor(db, ctx, Permission.PR_CREATE, resource=resource, human_only=True)
        ensure_owner(db, ctx, pr_id)

    def execute() -> PurchaseRequestResult:
        pr = db.get(PurchaseRequest, pr_id, with_for_update=True, populate_existing=True)
        if pr is None:
            raise not_found("purchase_request", pr_id)
        steps = list(db.scalars(select(ApprovalStep).where(ApprovalStep.pr_id == pr_id)
                                .order_by(ApprovalStep.sequence).with_for_update()
                                .execution_options(populate_existing=True)))
        check_actor(db, ctx, Permission.PR_CREATE, resource=resource, human_only=True, lock=True)

        def refuse(code: str, message: str) -> BusinessError:
            return BusinessError(code, message, entity_type="purchase_request", entity_id=pr_id,
                                 audit_action="purchase_request.cancel_refused")

        if pr.status not in PR_OPEN_STATUSES:
            raise refuse("INVALID_STATE", f"A request that is {pr.status} cannot be cancelled")
        if pr.version != data.expected_version:
            raise refuse("STALE_VERSION", "The request changed since you loaded it; reload")
        pending = [s.approver_id for s in steps if s.status == "Pending"]
        for s in steps:
            if s.status in ("Waiting", "Pending", "Blocked"):
                s.status, s.version = "Cancelled", s.version + 1
        previous = pr.status
        pr.status, pr.status_reason = "Cancelled", f"Cancelled by the requester: {data.reason}"
        pr.version += 1
        audit.record(db, action="purchase_request.cancelled", outcome="success",
                     actor_employee_id=ctx.employee_id, actor_type=ctx.actor_type,
                     entity_type="purchase_request", entity_id=pr_id,
                     details={"status_from": previous, "status_to": pr.status,
                              "comment": data.reason})
        notify(db, pending, kind="REQUEST_CANCELLED", title=f"{pr_id} was cancelled",
               body="The requester withdrew the request; no decision is needed.",
               entity_type="purchase_request", entity_id=pr_id, time=time)
        db.flush()
        return _result(db, pr, steps)

    return run_command(db, ctx, operation=f"purchase_request.cancel:{pr_id}", key=key,
                       payload=data, result_type=PurchaseRequestResult, authorize=authorize,
                       execute=execute, time=time, ttl_hours=ttl_hours,
                       entity_type="purchase_request", entity_id=pr_id)


# ---- reference resolution (M4 boundary) -----------------------------------------------------

def resolve(db: Session, ctx: AuthContext, kind: str, term: str) -> list[Ref]:
    """Trusted lookup of a material or vendor by id or name. Exact id or exact
    name wins; otherwise every partial name match is returned for the user to
    choose from. Never guesses."""
    require(db, ctx, Permission.CATALOG_READ, resource=f"resolve.{kind}")
    model, key = {"material": (RawMaterial, RawMaterial.material_id),
                  "vendor": (Vendor, Vendor.vendor_id)}[kind]
    term = term.strip()
    if not term:
        return []
    rows = db.scalars(select(model).where(or_(func.upper(key) == term.upper(),
                                              func.lower(model.name) == term.lower()))).all()
    if not rows:
        rows = db.scalars(select(model).where(model.name.icontains(term, autoescape=True))
                          .order_by(key).limit(10)).all()
    return [Ref(id=getattr(r, key.key), name=r.name, status=getattr(r, "status", None))
            for r in rows]
