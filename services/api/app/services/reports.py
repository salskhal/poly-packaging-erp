"""Overview and derived operational tasks (decision D10).

Tasks are derived from existing records at request time; there is no task
table. Each rule has an explicit audience, so the list is role- and
department-scoped. Sections a caller may not see are omitted, not zeroed.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Permission, permissions_for
from app.models import ApprovalStep, DepartmentApprover, PurchaseRequest
from app.models.procurement import PR_OPEN_STATUSES
from app.schemas.inventory import CoverageStatus
from app.schemas.reports import (
    InventoryOverview,
    Overview,
    ProductionOverview,
    PurchasingOverview,
    ReceivablesOverview,
    RequestsOverview,
    SalesOverview,
    Task,
    TaskList,
)
from app.schemas.sales import AttentionLevel
from app.services import finance, inventory, procurement, routing, sales
from app.services.auth import AuthContext

DERIVATION = ("Tasks are derived at request time from approval steps, purchase requests, "
              "inventory positions, purchase orders, sales orders, production orders and (Finance "
              "only) invoices. Nothing is stored; a task disappears when its source record changes.")


def _has_task_visibility(ctx: AuthContext, perm: Permission) -> bool:
    """Read-only task visibility: for agent contexts (which strip human-only
    write permissions), still surface human-action reminders for the caller's
    live DB role without granting any write capability."""
    if ctx.has(perm):
        return True
    return ctx.actor_type == "agent_tool" and perm in permissions_for(ctx.role)


def operational_departments(db: Session, ctx: AuthContext) -> set[str]:
    """The caller's own department plus, for managers, the departments they are the
    configured department approver for (including documented fallback rows)."""
    depts = {ctx.department_code}
    if ctx.role == "MANAGER" and _has_task_visibility(ctx, Permission.APPROVAL_DECIDE):
        depts |= set(db.scalars(select(DepartmentApprover.department_code)
                                .where(DepartmentApprover.approver_employee_id == ctx.employee_id)))
    return depts


def derive_tasks(db: Session, ctx: AuthContext, *, as_of: date, timezone: str) -> TaskList:
    tasks: list[Task] = []
    depts = operational_departments(db, ctx)

    def add(**kw) -> None:  # type: ignore[no-untyped-def]
        tasks.append(Task(**kw))

    if ctx.has(Permission.APPROVAL_DECIDE):
        for a in procurement.assigned_approvals(db, ctx):
            r = a.request
            add(task_id=f"approval:{a.pr_id}:{a.sequence}", task_type="APPROVAL_DECISION",
                priority="high" if r.priority in ("High", "Urgent") else "normal",
                title=f"Decide {a.pr_id} ({a.approval_level.replace('_', ' ').lower()} stage)",
                detail=f"{r.requester.name} requests {r.quantity.normalize():f} {r.unit} of "
                       f"{r.material.name} from {r.vendor.name}. {a.eligibility_note}",
                entity_type="purchase_request", entity_id=a.pr_id, audience="assigned approver")
    elif _has_task_visibility(ctx, Permission.APPROVAL_DECIDE):
        rows = db.execute(
            select(ApprovalStep, PurchaseRequest)
            .join(PurchaseRequest, PurchaseRequest.pr_id == ApprovalStep.pr_id)
            .where(ApprovalStep.approver_id == ctx.employee_id, ApprovalStep.status == "Pending")
            .order_by(PurchaseRequest.request_date, ApprovalStep.pr_id, ApprovalStep.sequence)
        ).all()
        for step, pr in rows:
            add(task_id=f"approval:{pr.pr_id}:{step.sequence}", task_type="APPROVAL_DECISION",
                priority="high" if pr.priority in ("High", "Urgent") else "normal",
                title=f"Decide {pr.pr_id} ({step.approval_level.replace('_', ' ').lower()} stage)",
                detail=(f"Pending {step.approval_level.replace('_', ' ').lower()} approval for "
                        f"{pr.quantity.normalize():f} {pr.unit} of {pr.material_id} "
                        f"from {pr.vendor_id}. Requires human approval in the ERP portal."),
                entity_type="purchase_request", entity_id=pr.pr_id, audience="assigned approver")

    for pr in db.scalars(select(PurchaseRequest)
                         .where(PurchaseRequest.requester_id == ctx.employee_id,
                                PurchaseRequest.status.in_(PR_OPEN_STATUSES))
                         .order_by(PurchaseRequest.pr_id)):
        add(task_id=f"my-request:{pr.pr_id}", task_type="MY_REQUEST_IN_PROGRESS", priority="low",
            title=f"{pr.pr_id} is {pr.status.lower()}",
            detail="No action needed from you unless the approver asks for changes.",
            entity_type="purchase_request", entity_id=pr.pr_id, audience="requester")

    if "PROCUREMENT" in depts and ctx.has(Permission.INVENTORY_READ):
        for p in inventory.material_positions(db, ctx, as_of=as_of):
            vendor_note = ""
            if p.preferred_vendor and p.preferred_vendor.status != "Active":
                vendor_note = (f" Preferred vendor {p.preferred_vendor.id} is "
                               f"{p.preferred_vendor.status}: BR04 blocks a request to it.")
            if p.coverage_status is CoverageStatus.BELOW_REORDER_UNCOVERED:
                add(task_id=f"replenish:{p.material_id}", task_type="REPLENISH_MATERIAL",
                    priority="high", title=f"Replenish {p.material_id} {p.name}",
                    detail=p.explanation + vendor_note, entity_type="raw_material",
                    entity_id=p.material_id, audience="procurement")
            elif p.coverage_status is CoverageStatus.BELOW_REORDER_INBOUND_UNCONFIRMED:
                pos = ", ".join(i.po_id for i in p.inbound_purchase_orders if not i.outstanding_known)
                add(task_id=f"confirm-inbound:{p.material_id}", task_type="CONFIRM_INBOUND_QUANTITY",
                    priority="normal", title=f"Confirm inbound quantity for {p.material_id} ({pos})",
                    detail=p.explanation, entity_type="raw_material", entity_id=p.material_id,
                    audience="procurement")
    if "PROCUREMENT" in depts and ctx.has(Permission.PURCHASE_ORDER_READ):
        for po in (p for p in procurement.pending_purchase_orders(db, ctx, as_of=as_of).orders
                   if p.overdue):
            add(task_id=f"expedite:{po.po_id}", task_type="EXPEDITE_PURCHASE_ORDER", priority="high",
                title=f"Expedite {po.po_id} ({po.vendor.name})",
                detail=f"Expected {po.expected_delivery}; {po.days_overdue} day(s) overdue.",
                entity_type="purchase_order", entity_id=po.po_id, audience="procurement")

    if ctx.has(Permission.SALES_READ):
        attention = sales.orders_requiring_attention(db, ctx, as_of=as_of, timezone=timezone).orders
        if _has_task_visibility(ctx, Permission.SO_HOLD_REVIEW):
            for so in (o for o in attention if o.attention.is_blocked):
                add(task_id=f"hold-review:{so.so_id}", task_type="HOLD_REVIEW", priority="high",
                    title=f"Hold review required for {so.so_id} ({so.customer.name})",
                    detail=" ".join(r.message for r in so.attention.reasons
                                    if r.category.value == "BLOCKED")
                    + (" Release is authorised: release the order in the ERP portal."
                       if so.hold.review_state == "RELEASE_AUTHORISED"
                       else " Record a hold review on the order in the ERP portal."),
                    entity_type="sales_order", entity_id=so.so_id, audience="hold reviewer")
        if "SALES" in depts:
            for so in attention:
                add(task_id=f"order-follow-up:{so.so_id}", task_type="ORDER_FOLLOW_UP",
                    priority="high" if so.attention.level is not AttentionLevel.AT_RISK else "normal",
                    title=f"Follow up {so.so_id} ({so.attention.level.value.replace('_', ' ').lower()})",
                    detail=" ".join(r.message for r in so.attention.reasons),
                    entity_type="sales_order", entity_id=so.so_id, audience="sales")

    if "PRODUCTION" in depts and ctx.has(Permission.PRODUCTION_READ):
        for mo in sales.production_status(db, ctx, as_of=as_of).orders:
            if mo.behind_schedule or mo.target_after_requested_delivery:
                why = ("missed its target completion" if mo.behind_schedule
                       else "targets completion after the requested delivery date")
                add(task_id=f"production:{mo.mo_id}", task_type="PRODUCTION_FOLLOW_UP",
                    priority="high", title=f"{mo.mo_id} {why}",
                    detail=f"Target {mo.target_completion}; sales order {mo.sales_order_id} "
                           f"requested {mo.sales_order_requested_delivery}.",
                    entity_type="production_order", entity_id=mo.mo_id, audience="production")

    if ctx.has(Permission.FINANCE_READ):
        for c in finance.receivables_report(db, ctx, as_of=as_of).customers:
            if c.overdue_aed > 0:
                add(task_id=f"collect:{c.customer.id}", task_type="COLLECT_OVERDUE_RECEIVABLE",
                    priority="high" if c.max_days_overdue > 60 else "normal",
                    title=f"Collect overdue balance from {c.customer.name}",
                    detail=f"AED {c.overdue_aed:,.2f} overdue (oldest {c.max_days_overdue} days). "
                           "Synthetic demonstration receivables.",
                    entity_type="customer", entity_id=c.customer.id, audience="finance")

    if _has_task_visibility(ctx, Permission.ADMIN_APPROVAL_CONFIG):
        for pr in db.scalars(select(PurchaseRequest).where(PurchaseRequest.status == "Approval Blocked")
                             .order_by(PurchaseRequest.pr_id)):
            add(task_id=f"blocked-approval:{pr.pr_id}", task_type="RESOLVE_BLOCKED_APPROVAL",
                priority="high", title=f"{pr.pr_id}: no eligible approver",
                detail=pr.status_reason or "Approval routing configuration needs attention.",
                entity_type="purchase_request", entity_id=pr.pr_id, audience="administrator")
        # A pending approver who has since become ineligible stalls the request just the same.
        stalled = db.execute(
            select(PurchaseRequest, ApprovalStep)
            .join(ApprovalStep, ApprovalStep.pr_id == PurchaseRequest.pr_id)
            .where(ApprovalStep.status == "Pending", PurchaseRequest.status.in_(PR_OPEN_STATUSES))
            .order_by(PurchaseRequest.pr_id)).all()
        for pr, step in stalled:
            why = (routing.ineligibility(db, step.approver_id, step.approval_level, pr.requester_id)
                   if step.approver_id else "no approver is assigned")
            if why:
                add(task_id=f"blocked-approval:{pr.pr_id}", task_type="RESOLVE_BLOCKED_APPROVAL",
                    priority="high", title=f"{pr.pr_id}: assigned approver is not eligible",
                    detail=f"The pending stage cannot be decided: {why}.",
                    entity_type="purchase_request", entity_id=pr.pr_id, audience="administrator")

    order = {"high": 0, "normal": 1, "low": 2}
    tasks.sort(key=lambda t: (order[t.priority], t.task_type, t.task_id))
    return TaskList(as_of=as_of, tasks=tasks, derivation=DERIVATION)


def overview(db: Session, ctx: AuthContext, *, as_of: date, timezone: str) -> Overview:
    omitted: list[str] = []
    inv = pur = sal = prod = month = rec = None
    if ctx.has(Permission.INVENTORY_READ):
        summary = inventory.inventory_summary(db, ctx, as_of=as_of)
        inv = InventoryOverview(
            raw_materials=summary.raw_materials,
            finished_goods_below_warehouse_reorder=[f.sku for f in summary.finished_goods
                                                    if f.below_warehouse_reorder],
            products_without_inventory_record=[f.sku for f in summary.finished_goods
                                               if not f.has_inventory_record])
    else:
        omitted.append("inventory")
    if ctx.has(Permission.PURCHASE_ORDER_READ):
        p = procurement.pending_purchase_orders(db, ctx, as_of=as_of)
        pur = PurchasingOverview(pending_purchase_orders=len(p.orders),
                                 overdue_purchase_orders=p.overdue_count,
                                 unknown_outstanding_purchase_orders=p.unknown_outstanding_count)
    else:
        omitted.append("purchasing")
    if ctx.has(Permission.SALES_READ):
        att = sales.orders_requiring_attention(db, ctx, as_of=as_of, timezone=timezone)
        every = sales.evaluate_orders(db, ctx, as_of=as_of)
        sal = SalesOverview(
            open_orders=sum(1 for o in every if o.status not in sales.CLOSED_SO_STATUSES),
            requiring_attention=att.counts["total"], blocked=att.counts["BLOCKED"],
            delayed=att.counts["DELAYED"], at_risk=att.counts["AT_RISK"],
            overdue=att.counts["overdue"])
    else:
        omitted.append("sales")
    if ctx.has(Permission.PRODUCTION_READ):
        ps = sales.production_status(db, ctx, as_of=as_of)
        prod = ProductionOverview(counts_by_status=ps.counts_by_status,
                                  behind_schedule=ps.behind_schedule)
    else:
        omitted.append("production")
    if ctx.has(Permission.SALES_READ) and ctx.has(Permission.COMMERCIAL_READ):
        month = sales.monthly_sales(db, ctx, as_of=as_of, timezone=timezone).current
    else:
        omitted.append("sales_this_month")
    if ctx.has(Permission.FINANCE_READ):
        r = finance.receivables_report(db, ctx, as_of=as_of)
        rec = ReceivablesOverview(outstanding_aed=r.totals.outstanding_aed,
                                  overdue_aed=r.totals.overdue_aed,
                                  customers_with_outstanding=r.totals.customers_with_outstanding,
                                  synthetic=r.provenance.synthetic)
    else:
        omitted.append("receivables")
    my_open = procurement.list_purchase_requests(db, ctx, mine=True, open_only=True, limit=1).total
    pending = (len(procurement.assigned_approvals(db, ctx))
               if ctx.has(Permission.APPROVAL_DECIDE) else None)
    tasks = derive_tasks(db, ctx, as_of=as_of, timezone=timezone)
    return Overview(as_of=as_of, business_timezone=timezone, inventory=inv, purchasing=pur,
                    sales=sal, production=prod,
                    requests=RequestsOverview(my_open_requests=my_open,
                                              pending_approvals_assigned_to_me=pending),
                    sales_this_month=month, receivables=rec, omitted_sections=omitted,
                    open_tasks=len(tasks.tasks))
