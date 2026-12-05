"""Sales and production read services: sales orders with attention and BR07
hold indicators, monthly order intake, production orders.

Business dates come from the injectable clock in the business time zone
(Asia/Dubai); callers pass ``as_of``. No expected order ID appears here.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.permissions import Permission
from app.models import Customer, Employee, InventoryBalance, Product, ProductionOrder, SalesOrder
from app.schemas.common import MAX_PAGE, Page, QtyByUnit, Ref
from app.schemas.sales import (
    Attention,
    AttentionCategory,
    AttentionLevel,
    AttentionReason,
    AttentionReport,
    HoldStatus,
    LinkedProductionOrder,
    MonthlySalesOrder,
    MonthlySalesReport,
    MonthTotals,
    ProductionOrderOut,
    ProductionStatusReport,
    SalesOrderDetail,
    SalesOrderOut,
    SalesStatusTotal,
)
from app.services.access import commercial, commercial_restrictions, not_found, require
from app.services.auth import AuthContext

ZERO = Decimal("0")
ZERO_AED = Decimal("0.00")  # money sums keep two decimals even when empty
MIN_YEAR, MAX_YEAR = 2000, 2100  # report months outside this range are rejected (422)
CLOSED_SO_STATUSES = ("Dispatched", "Cancelled")
# Statuses where finished goods are already secured for dispatch.
GOODS_SECURED_STATUSES = ("Ready to Dispatch", "Dispatched", "Cancelled")
CLOSED_MO_STATUSES = ("Completed", "Cancelled")
SO_VALUE_FIELDS = ["unit_price_aed", "total_value_aed"]
HOLD_NOTE = ("BR07: this order cannot be released without an authorised hold review "
             "(Manager or Finance). A review covers only the hold state that was reviewed.")

ATTENTION_DEFINITIONS = {
    "BLOCKED": "Customer, order or product is On Hold (BR07) and no current authorised review "
               "lifts it; an order whose own status is On Hold stays blocked until released.",
    "DELAYED": "A recorded date has passed: the requested delivery date (order not dispatched) or "
               "a linked production order's target completion (not completed).",
    "AT_RISK": "A recorded state threatens fulfilment: status Pending Inventory, finished-goods "
               "stock below the ordered quantity with no completed production order, no "
               "finished-goods inventory record, or production targeted after the requested "
               "delivery date.",
    "note": "Overdue and blocked are reported separately: an order can be both. Finished-goods "
            "stock is compared per order without allocation across orders.",
}


def _fmt(q: Decimal) -> str:
    return f"{q.normalize():,f}"


def underlying_holds(so: SalesOrder, customer: Customer | None,
                     product: Product | None) -> list[tuple[str, str]]:
    """What is on hold right now, regardless of any review."""
    out = []
    if customer is not None and customer.status == "On Hold":
        out.append(("CUSTOMER_ON_HOLD", f"Customer {customer.customer_id} ({customer.name}) is "
                    "On Hold; BR07 requires an authorised review before release."))
    if so.status == "On Hold":
        out.append(("ORDER_ON_HOLD", "The order status is On Hold."))
    if product is not None and product.status == "On Hold":
        out.append(("PRODUCT_ON_HOLD",
                    f"Product {product.sku} ({product.product_name}) is On Hold."))
    return out


def hold_snapshot(so: SalesOrder, customer: Customer | None, product: Product | None) -> str:
    """Identity of a hold state: each revision grows when that row ENTERS On Hold
    (database trigger), so a re-applied hold never matches an old review."""
    return (f"{so.so_id}:{so.hold_revision}|"
            f"{so.customer_id}:{customer.hold_revision if customer else 0}|"
            f"{so.sku}:{product.hold_revision if product else 0}")


def hold_token(so: SalesOrder, customer: Customer | None, product: Product | None) -> str:
    """Opaque digest of what a reviewer was shown; also changes if a hold is lifted."""
    state = "|".join([hold_snapshot(so, customer, product), so.status,
                      customer.status if customer else "", product.status if product else "",
                      so.hold_review_decision or ""])
    return hashlib.sha256(state.encode()).hexdigest()[:32]


def review_is_current(so: SalesOrder, customer: Customer | None,
                      product: Product | None) -> bool:
    return (so.hold_review_decision is not None
            and so.hold_reviewed_snapshot == hold_snapshot(so, customer, product))


def review_state(so: SalesOrder, customer: Customer | None, product: Product | None) -> str:
    holds = underlying_holds(so, customer, product)
    current = review_is_current(so, customer, product)
    if current and so.hold_review_decision == "Released":
        return "RELEASE_AUTHORISED" if holds else "RELEASED"
    if not holds:
        return "NOT_APPLICABLE"
    if so.hold_review_decision is None:
        return "REVIEW_REQUIRED"
    return "KEPT_ON_HOLD" if current else "REVIEW_STALE"


def hold_reasons(so: SalesOrder, customer: Customer | None,
                 product: Product | None) -> list[tuple[str, str]]:
    """The single blocking predicate (BR07) shared by every report and the write side.

    A *current* authorising review lifts customer and product holds for this
    order. The order's own On Hold status keeps blocking until it is released."""
    holds = underlying_holds(so, customer, product)
    if so.hold_review_decision == "Released" and review_is_current(so, customer, product):
        return [h for h in holds if h[0] == "ORDER_ON_HOLD"]
    return holds


def classify_attention(so: SalesOrder, customer: Customer | None, product: Product | None,
                       mos: list[ProductionOrder], fg_on_hand: Decimal | None,
                       as_of: date) -> Attention:
    reasons: list[AttentionReason] = []

    def add(code: str, cat: AttentionCategory, msg: str) -> None:
        reasons.append(AttentionReason(code=code, category=cat, message=msg))

    if so.status not in CLOSED_SO_STATUSES:
        for code, msg in hold_reasons(so, customer, product):
            add(code, AttentionCategory.BLOCKED, msg)
        if so.requested_delivery is not None and so.requested_delivery < as_of:
            days = (as_of - so.requested_delivery).days
            add("OVERDUE_DELIVERY", AttentionCategory.DELAYED,
                f"Requested delivery {so.requested_delivery.isoformat()} passed {days} day(s) ago "
                f"and the order is not dispatched (status {so.status}).")
        open_mos = [m for m in mos if m.status not in CLOSED_MO_STATUSES]
        for m in open_mos:
            if m.target_completion is not None and m.target_completion < as_of:
                add("PRODUCTION_BEHIND_SCHEDULE", AttentionCategory.DELAYED,
                    f"{m.mo_id} ({m.status}) missed its target completion "
                    f"{m.target_completion.isoformat()}.")
            elif (m.target_completion is not None and so.requested_delivery is not None
                  and m.target_completion > so.requested_delivery):
                add("PRODUCTION_TARGET_AFTER_DELIVERY", AttentionCategory.AT_RISK,
                    f"{m.mo_id} targets {m.target_completion.isoformat()}, after the requested "
                    f"delivery {so.requested_delivery.isoformat()}.")
        if so.status == "Pending Inventory":
            add("PENDING_INVENTORY", AttentionCategory.AT_RISK,
                "The order status is Pending Inventory.")
        if so.status not in GOODS_SECURED_STATUSES:
            completed = any(m.status == "Completed" for m in mos)
            if fg_on_hand is None:
                add("NO_FINISHED_GOODS_RECORD", AttentionCategory.AT_RISK,
                    f"No finished-goods inventory record exists for {so.sku} in {so.unit}"
                    + ("" if mos else ", and no production order is linked") + ".")
            elif fg_on_hand < so.quantity and not completed:
                plan = "; ".join(f"{m.mo_id} {m.status}" + (
                    f", target {m.target_completion.isoformat()}" if m.target_completion else "")
                    for m in open_mos) or "no open production order"
                add("FINISHED_GOODS_SHORTFALL", AttentionCategory.AT_RISK,
                    f"{_fmt(fg_on_hand)} {so.unit} on hand against {_fmt(so.quantity)} ordered "
                    f"({plan}).")
    cats = {r.category for r in reasons}
    level = (AttentionLevel.BLOCKED if AttentionCategory.BLOCKED in cats
             else AttentionLevel.DELAYED if AttentionCategory.DELAYED in cats
             else AttentionLevel.AT_RISK if AttentionCategory.AT_RISK in cats
             else AttentionLevel.NONE)
    return Attention(requires_attention=bool(reasons), level=level,
                     is_blocked=AttentionCategory.BLOCKED in cats,
                     is_overdue=any(r.code == "OVERDUE_DELIVERY" for r in reasons),
                     is_at_risk=AttentionCategory.AT_RISK in cats, reasons=reasons)


class _SalesData:
    def __init__(self, db: Session) -> None:
        self.customers = {c.customer_id: c for c in db.scalars(select(Customer))}
        self.products = {p.sku: p for p in db.scalars(select(Product))}
        self.emp = {e.employee_id: e for e in db.scalars(select(Employee))}
        self.mos: dict[str, list[ProductionOrder]] = defaultdict(list)
        for m in db.scalars(select(ProductionOrder).where(ProductionOrder.sales_order_id.is_not(None))
                            .order_by(ProductionOrder.mo_id)):
            self.mos[m.sales_order_id or ""].append(m)
        self.fg: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
        for b in db.scalars(select(InventoryBalance).where(InventoryBalance.sku.is_not(None))):
            self.fg[(b.sku or "", b.unit)] += b.on_hand_qty

    def fg_on_hand(self, sku: str, unit: str) -> Decimal | None:
        return self.fg.get((sku, unit))


def _hold_out(ctx: AuthContext, so: SalesOrder, c: Customer | None, p: Product | None,
              reviewer: Employee | None, att: Attention) -> HoldStatus:
    holds = underlying_holds(so, c, p)
    state = review_state(so, c, p)
    open_ = so.status not in CLOSED_SO_STATUSES
    reviewer_here = ctx.actor_type == "human" and ctx.has(Permission.SO_HOLD_REVIEW)
    can_review = reviewer_here and open_ and bool(holds)
    can_release = reviewer_here and so.status == "On Hold" and state == "RELEASE_AUTHORISED"
    return HoldStatus(
        customer_on_hold=bool(c and c.status == "On Hold"), order_on_hold=so.status == "On Hold",
        product_on_hold=bool(p and p.status == "On Hold"),
        review_required=att.is_blocked and state != "RELEASE_AUTHORISED", review_state=state,
        last_review_decision=so.hold_review_decision,
        last_reviewed_by=Ref(id=reviewer.employee_id, name=reviewer.full_name)
        if reviewer else None,
        last_reviewed_at=so.hold_reviewed_at,
        last_review_reason=so.hold_review_reason if ctx.has(Permission.SO_HOLD_REVIEW) else None,
        can_review=can_review, release_available=can_release,
        hold_token=hold_token(so, c, p) if can_review or can_release else None,
        note=HOLD_NOTE if holds and open_ else None)


def _so_out(ctx: AuthContext, so: SalesOrder, d: _SalesData, as_of: date) -> dict:
    c = d.customers.get(so.customer_id)
    p = d.products.get(so.sku)
    mos = d.mos.get(so.so_id, [])
    fg = d.fg_on_hand(so.sku, so.unit)
    att = classify_attention(so, c, p, mos, fg, as_of)
    reviewer = d.emp.get(so.hold_reviewed_by or "")
    return dict(
        so_id=so.so_id, order_date=so.order_date,
        customer=Ref(id=so.customer_id, name=c.name if c else so.customer_id,
                     status=c.status if c else None),
        product=Ref(id=so.sku, name=p.product_name if p else so.sku, status=p.status if p else None),
        quantity=so.quantity, unit=so.unit, unit_price_aed=commercial(ctx, so.unit_price_aed),
        total_value_aed=commercial(ctx, so.total_value_aed), status=so.status,
        requested_delivery=so.requested_delivery, finished_goods_on_hand=fg,
        production_orders=[LinkedProductionOrder(
            mo_id=m.mo_id, status=m.status, planned_quantity=m.planned_quantity, unit=m.unit,
            target_completion=m.target_completion) for m in mos]
        if ctx.has(Permission.PRODUCTION_READ) else [],
        hold=_hold_out(ctx, so, c, p, reviewer, att),
        attention=att, record_source=so.record_source)


def evaluate_orders(db: Session, ctx: AuthContext, *, as_of: date,
                    customer_id: str | None = None) -> list[SalesOrderOut]:
    """Every sales order with its computed attention (no pagination: for reports)."""
    require(db, ctx, Permission.SALES_READ, resource="sales_orders")
    stmt = select(SalesOrder).order_by(SalesOrder.order_date.desc(), SalesOrder.so_id.desc())
    if customer_id:
        stmt = stmt.where(SalesOrder.customer_id == customer_id)
    d = _SalesData(db)
    return [SalesOrderOut(**_so_out(ctx, so, d, as_of)) for so in db.scalars(stmt)]


def list_sales_orders(db: Session, ctx: AuthContext, *, as_of: date, status: str | None = None,
                      customer_id: str | None = None, attention_only: bool = False,
                      limit: int = 100, offset: int = 0) -> Page[SalesOrderOut]:
    require(db, ctx, Permission.SALES_READ, resource="sales_orders")
    stmt = select(SalesOrder)
    if status:
        stmt = stmt.where(SalesOrder.status == status)
    if customer_id:
        stmt = stmt.where(SalesOrder.customer_id == customer_id)
    d = _SalesData(db)
    ordered = stmt.order_by(SalesOrder.order_date.desc(), SalesOrder.so_id.desc())
    limit = min(limit, MAX_PAGE)
    if attention_only:  # classification is computed, so filter after evaluation
        items = [SalesOrderOut(**_so_out(ctx, so, d, as_of)) for so in db.scalars(ordered)]
        items = [i for i in items if i.attention.requires_attention]
        total, items = len(items), items[offset:offset + limit]
    else:
        total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        items = [SalesOrderOut(**_so_out(ctx, so, d, as_of))
                 for so in db.scalars(ordered.limit(limit).offset(offset))]
    return Page[SalesOrderOut](items=items, total=total, limit=limit, offset=offset,
                               restricted_fields=commercial_restrictions(ctx, SO_VALUE_FIELDS))


def get_sales_order(db: Session, ctx: AuthContext, so_id: str, *, as_of: date) -> SalesOrderDetail:
    require(db, ctx, Permission.SALES_READ, resource="sales_order")
    so = db.get(SalesOrder, so_id)
    if so is None:
        raise not_found("sales_order", so_id)
    return SalesOrderDetail(**_so_out(ctx, so, _SalesData(db), as_of),
                            restricted_fields=commercial_restrictions(ctx, SO_VALUE_FIELDS))


def orders_requiring_attention(db: Session, ctx: AuthContext, *, as_of: date,
                               timezone: str) -> AttentionReport:
    evaluated = [o for o in evaluate_orders(db, ctx, as_of=as_of) if o.attention.requires_attention]
    severity = {AttentionLevel.BLOCKED: 0, AttentionLevel.DELAYED: 1, AttentionLevel.AT_RISK: 2}
    orders = sorted(evaluated, key=lambda o: (severity.get(o.attention.level, 3), o.so_id))
    counts = {lvl.value: sum(1 for o in orders if o.attention.level is lvl)
              for lvl in (AttentionLevel.BLOCKED, AttentionLevel.DELAYED, AttentionLevel.AT_RISK)}
    counts["overdue"] = sum(1 for o in orders if o.attention.is_overdue)
    counts["total"] = len(orders)
    return AttentionReport(as_of=as_of, business_timezone=timezone, counts=counts, orders=orders,
                           definitions=ATTENTION_DEFINITIONS,
                           restricted_fields=commercial_restrictions(ctx, SO_VALUE_FIELDS))


# ---- monthly sales (order intake) --------------------------------------------------------

def parse_month(month: str | None, as_of: date) -> date:
    if month is None:
        return as_of.replace(day=1)
    try:
        y, m = month.split("-")
        if len(y) != 4 or len(m) != 2 or not MIN_YEAR <= int(y) <= MAX_YEAR:
            raise ValueError
        return date(int(y), int(m), 1)
    except ValueError:
        raise AppError(f"month must use the format YYYY-MM with a year from {MIN_YEAR} to "
                       f"{MAX_YEAR}", code="VALIDATION_ERROR", status_code=422) from None


def _next_month(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def _prev_month(d: date) -> date:
    return date(d.year - (d.month == 1), (d.month - 2) % 12 + 1, 1)


def _month_totals(orders: list[SalesOrder], customers: dict[str, Customer],
                  products: dict[str, Product], start: date) -> MonthTotals:
    end = _next_month(start)
    rows = [o for o in orders if start <= o.order_date < end]
    cancelled = [o for o in rows if o.status == "Cancelled"]
    live = [o for o in rows if o.status != "Cancelled"]
    held = [o for o in live if _on_hold(o, customers, products)]
    gross = sum((o.total_value_aed for o in live), ZERO_AED)
    held_v = sum((o.total_value_aed for o in held), ZERO_AED)
    return MonthTotals(
        month=start.strftime("%Y-%m"), period_start=start, period_end_exclusive=end,
        order_count=len(live), gross_order_intake_aed=gross, on_hold_order_count=len(held),
        on_hold_value_aed=held_v, order_intake_excluding_on_hold_aed=gross - held_v,
        cancelled_order_count=len(cancelled),
        cancelled_value_aed=sum((o.total_value_aed for o in cancelled), ZERO_AED))


def _on_hold(o: SalesOrder, customers: dict[str, Customer], products: dict[str, Product]) -> bool:
    return bool(hold_reasons(o, customers.get(o.customer_id), products.get(o.sku)))


def monthly_sales(db: Session, ctx: AuthContext, *, as_of: date, timezone: str,
                  month: str | None = None) -> MonthlySalesReport:
    require(db, ctx, Permission.SALES_READ, resource="reports.monthly_sales")
    require(db, ctx, Permission.COMMERCIAL_READ, resource="reports.monthly_sales")
    start = parse_month(month, as_of)
    prev = _prev_month(start)
    end = _next_month(start)
    orders = db.scalars(select(SalesOrder).where(SalesOrder.order_date >= prev,
                                                 SalesOrder.order_date < end)
                        .order_by(SalesOrder.order_date, SalesOrder.so_id)).all()
    customers = {c.customer_id: c for c in db.scalars(select(Customer))}
    products = {p.sku: p for p in db.scalars(select(Product))}
    current = [o for o in orders if o.order_date >= start]
    by_status: dict[str, list[SalesOrder]] = defaultdict(list)
    for o in current:
        by_status[o.status].append(o)
    is_current = start == as_of.replace(day=1)
    return MonthlySalesReport(
        metric="order_intake",
        definition="Order intake: the AED value (Total_Value_AED) of sales orders whose Order_Date "
                   "falls in the calendar month, in the business time zone. It is NOT invoiced, "
                   "recognised or collected revenue. Cancelled orders are excluded from the gross "
                   "figure; orders on hold (order, customer or product, BR07) are included in the gross "
                   "figure and also reported separately.",
        currency="AED", as_of=as_of, business_timezone=timezone, is_current_month=is_current,
        is_partial_month=start <= as_of < end, current=_month_totals(orders, customers, products, start),
        previous=_month_totals(orders, customers, products, prev),
        by_status=[SalesStatusTotal(status=s, order_count=len(v),
                                    value_aed=sum((o.total_value_aed for o in v), ZERO_AED))
                   for s, v in sorted(by_status.items())],
        orders=[MonthlySalesOrder(
            so_id=o.so_id, order_date=o.order_date,
            customer=Ref(id=o.customer_id, name=customers[o.customer_id].name
                         if o.customer_id in customers else o.customer_id),
            status=o.status, total_value_aed=o.total_value_aed, on_hold=_on_hold(o, customers, products),
            cancelled=o.status == "Cancelled") for o in current],
        disclosures=["Two figures are given because on-hold orders may not convert: "
                     "'gross_order_intake_aed' and 'order_intake_excluding_on_hold_aed'.",
                     "The workbook has no invoice or payment data for sales orders; collected "
                     "revenue cannot be derived from it."]
        + (["The month is still in progress (partial month)."] if start <= as_of < end else []))


# ---- production ---------------------------------------------------------------------------

def _mo_out(m: ProductionOrder, products: dict[str, Product], sos: dict[str, SalesOrder],
            as_of: date) -> ProductionOrderOut:
    p = products.get(m.sku)
    so = sos.get(m.sales_order_id or "")
    open_ = m.status not in CLOSED_MO_STATUSES
    return ProductionOrderOut(
        mo_id=m.mo_id, created_date=m.created_date,
        product=Ref(id=m.sku, name=p.product_name if p else m.sku, status=p.status if p else None),
        planned_quantity=m.planned_quantity, unit=m.unit, status=m.status,
        target_completion=m.target_completion, sales_order_id=m.sales_order_id,
        sales_order_requested_delivery=so.requested_delivery if so else None,
        behind_schedule=bool(open_ and m.target_completion and m.target_completion < as_of),
        target_after_requested_delivery=bool(
            open_ and so and so.requested_delivery and m.target_completion
            and m.target_completion > so.requested_delivery),
        record_source=m.record_source)


def list_production_orders(db: Session, ctx: AuthContext, *, as_of: date, status: str | None = None,
                           limit: int = 100, offset: int = 0) -> Page[ProductionOrderOut]:
    require(db, ctx, Permission.PRODUCTION_READ, resource="production_orders")
    stmt = select(ProductionOrder)
    if status:
        stmt = stmt.where(ProductionOrder.status == status)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    limit = min(limit, MAX_PAGE)
    rows = db.scalars(stmt.order_by(ProductionOrder.created_date.desc(), ProductionOrder.mo_id.desc())
                      .limit(limit).offset(offset)).all()
    products = {p.sku: p for p in db.scalars(select(Product))}
    sos = {s.so_id: s for s in db.scalars(select(SalesOrder))}
    return Page[ProductionOrderOut](items=[_mo_out(m, products, sos, as_of) for m in rows],
                                    total=total, limit=limit, offset=offset)


def get_production_order(db: Session, ctx: AuthContext, mo_id: str, *,
                         as_of: date) -> ProductionOrderOut:
    require(db, ctx, Permission.PRODUCTION_READ, resource="production_order")
    m = db.get(ProductionOrder, mo_id)
    if m is None:
        raise not_found("production_order", mo_id)
    products = {p.sku: p for p in db.scalars(select(Product))}
    so = db.get(SalesOrder, m.sales_order_id) if m.sales_order_id else None
    return _mo_out(m, products, {so.so_id: so} if so else {}, as_of)


def production_status(db: Session, ctx: AuthContext, *, as_of: date) -> ProductionStatusReport:
    require(db, ctx, Permission.PRODUCTION_READ, resource="reports.production_status")
    products = {p.sku: p for p in db.scalars(select(Product))}
    sos = {s.so_id: s for s in db.scalars(select(SalesOrder))}
    orders = [_mo_out(m, products, sos, as_of) for m in db.scalars(
        select(ProductionOrder).order_by(ProductionOrder.mo_id))]
    counts: dict[str, int] = defaultdict(int)
    qty: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for o in orders:
        counts[o.status] += 1
        qty[o.status][o.unit] += o.planned_quantity
    return ProductionStatusReport(
        as_of=as_of, counts_by_status=dict(sorted(counts.items())),
        behind_schedule=[o.mo_id for o in orders if o.behind_schedule],
        planned_quantity_by_status={s: [QtyByUnit(unit=u, quantity=q) for u, q in sorted(v.items())]
                                    for s, v in sorted(qty.items())},
        orders=orders)
