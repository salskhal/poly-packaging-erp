"""Inventory reporting: balances, material stock positions and the BR05
reorder classification (decision D1).

D1: ``Raw_Materials.Reorder_Level`` is the material-level BR05 threshold.
``Inventory.Reorder_Level`` is kept as a warehouse-level minimum and exposed
separately. Every classification is computed from the current records; no
material ID or expected answer appears in this module.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.permissions import Permission
from app.models import (
    InventoryBalance,
    InventoryMovement,
    Product,
    PurchaseOrder,
    RawMaterial,
    Vendor,
)
from app.schemas.common import MAX_PAGE, Page, QtyByUnit, Ref
from app.schemas.inventory import (
    CoverageStatus,
    FinishedGoodPosition,
    InboundPurchaseOrder,
    InventoryBalanceDetail,
    InventoryBalanceOut,
    InventorySummary,
    LowStockReport,
    LowStockSummary,
    MaterialStockPosition,
    MovementOut,
    UnitTotals,
    WarehousePosition,
)
from app.services.access import not_found, require
from app.services.auth import AuthContext

OPEN_PO_STATUSES = ("Open", "Partially Received")
ZERO = Decimal("0")

BR05_RULE = ("BR05 (decision D1): a raw material is below reorder when its on-hand quantity, "
             "summed over warehouses in the material's unit, is strictly below "
             "Raw_Materials.Reorder_Level. Known outstanding quantities on open purchase orders "
             "count as inbound cover; an open purchase order whose received quantity is unknown "
             "makes the cover unconfirmed.")
TS01_DISCLOSURE = (
    "Source inconsistency (TS01): the workbook scenario expects RM002, RM004 and RM006 'based on "
    "on-hand quantity', but no single threshold column reproduces that literally. Under the "
    "approved interpretation (D1, a prototype assumption, not a confirmed Stallion rule) the "
    "material-level rule flags every material listed under 'below_reorder'; the 'uncovered' list "
    "is the action list. Inventory.Reorder_Level (warehouse minimum) is shown separately and is "
    "not the BR05 trigger.")


@dataclass(frozen=True)
class Classification:
    status: CoverageStatus
    shortfall: Decimal
    shortfall_after_known_inbound: Decimal
    remaining_shortfall: Decimal | None
    partially_covered: bool


def classify(on_hand: Decimal, reorder_level: Decimal, known_inbound: Decimal,
             unknown_inbound_exists: bool) -> Classification:
    """Pure D1 classification (unit-tested independently of the database)."""
    below = on_hand < reorder_level
    shortfall = max(reorder_level - on_hand, ZERO)
    after_known = max(reorder_level - on_hand - known_inbound, ZERO)
    if not below:
        return Classification(CoverageStatus.SUFFICIENT, ZERO, ZERO, ZERO, False)
    if after_known == ZERO:
        return Classification(CoverageStatus.BELOW_REORDER_COVERED_BY_INBOUND, shortfall,
                              ZERO, ZERO, False)
    partial = known_inbound > ZERO
    if unknown_inbound_exists:
        # Some inbound quantity exists but cannot be quantified: the remaining
        # shortfall is genuinely indeterminate (never treated as zero or as full).
        return Classification(CoverageStatus.BELOW_REORDER_INBOUND_UNCONFIRMED, shortfall,
                              after_known, None, partial)
    return Classification(CoverageStatus.BELOW_REORDER_UNCOVERED, shortfall, after_known,
                          after_known, partial)


def _fmt(q: Decimal) -> str:
    return f"{q.normalize():,f}"


def _explain(m: RawMaterial, on_hand: Decimal, c: Classification, known: Decimal,
             inbound: list[InboundPurchaseOrder], has_record: bool,
             excluded: list[str]) -> str:
    u = m.unit
    stock = (f"{_fmt(on_hand)} {u} on hand" if has_record
             else f"no inventory record in {u} (treated as 0 {u})")
    if excluded:
        stock += f" (excluded, unit differs: {', '.join(excluded)})"
    if c.status is CoverageStatus.SUFFICIENT:
        return f"{stock}; at or above the material reorder level of {_fmt(m.reorder_level)} {u}."
    base = (f"{stock}, below the material reorder level of {_fmt(m.reorder_level)} {u} "
            f"(shortfall {_fmt(c.shortfall)} {u}).")
    if c.status is CoverageStatus.BELOW_REORDER_COVERED_BY_INBOUND:
        pos = ", ".join(f"{p.po_id} ({_fmt(p.outstanding_quantity or ZERO)} {u} outstanding)"
                        for p in inbound if p.outstanding_known)
        return f"{base} Covered by known inbound quantity: {pos}."
    if c.status is CoverageStatus.BELOW_REORDER_INBOUND_UNCONFIRMED:
        unknown = ", ".join(f"{p.po_id} ({p.unknown_reason})" for p in inbound
                            if not p.outstanding_known)
        known_txt = (f" Known inbound {_fmt(known)} {u} leaves "
                     f"{_fmt(c.shortfall_after_known_inbound)} {u}." if known > ZERO else "")
        return (f"{base}{known_txt} Inbound cover unconfirmed: the outstanding quantity of "
                f"{unknown} is not known, so the remaining shortfall cannot be determined.")
    if c.partially_covered:
        return (f"{base} Known inbound {_fmt(known)} {u} covers part of it; "
                f"{_fmt(c.remaining_shortfall or ZERO)} {u} remains uncovered.")
    return f"{base} No open purchase order covers it."


def _inbound_for(pos: list[PurchaseOrder], unit: str, vendors: dict[str, Vendor],
                 as_of: date) -> list[InboundPurchaseOrder]:
    out = []
    for po in pos:
        reason = None
        outstanding: Decimal | None = None
        if po.unit != unit:
            reason = f"purchase order unit {po.unit} differs from material unit {unit}"
        elif po.quantity_received is None:
            reason = "received quantity not recorded in source (decision D9)"
        else:
            outstanding = max(po.quantity - po.quantity_received, ZERO)
        v = vendors.get(po.vendor_id)
        out.append(InboundPurchaseOrder(
            po_id=po.po_id, status=po.status,
            vendor=Ref(id=po.vendor_id, name=v.name if v else po.vendor_id,
                       status=v.status if v else None),
            ordered_quantity=po.quantity, unit=po.unit, received_quantity=po.quantity_received,
            outstanding_quantity=outstanding, outstanding_known=outstanding is not None,
            unknown_reason=reason, expected_delivery=po.expected_delivery,
            overdue=(po.expected_delivery < as_of) if po.expected_delivery else None))
    return out


def _wh(b: InventoryBalance, unit: str) -> WarehousePosition:
    return WarehousePosition(
        inventory_id=b.inventory_id, warehouse=b.warehouse, unit=b.unit,
        on_hand_qty=b.on_hand_qty, warehouse_reorder_level=b.warehouse_reorder_level,
        below_warehouse_reorder=(b.on_hand_qty < b.warehouse_reorder_level)
        if b.warehouse_reorder_level is not None else None,
        unit_compatible=b.unit == unit)


def material_positions(db: Session, ctx: AuthContext, *, as_of: date,
                       material_ids: list[str] | None = None) -> list[MaterialStockPosition]:
    require(db, ctx, Permission.INVENTORY_READ, resource="inventory.material_positions")
    mq = select(RawMaterial).order_by(RawMaterial.material_id)
    if material_ids is not None:
        mq = mq.where(RawMaterial.material_id.in_(material_ids))
    materials = db.scalars(mq).all()
    ids = [m.material_id for m in materials]
    balances: dict[str, list[InventoryBalance]] = defaultdict(list)
    for b in db.scalars(select(InventoryBalance).where(InventoryBalance.material_id.in_(ids))
                        .order_by(InventoryBalance.warehouse, InventoryBalance.inventory_id)):
        balances[b.material_id or ""].append(b)
    open_pos: dict[str, list[PurchaseOrder]] = defaultdict(list)
    for po in db.scalars(select(PurchaseOrder).where(PurchaseOrder.material_id.in_(ids),
                                                    PurchaseOrder.status.in_(OPEN_PO_STATUSES))
                         .order_by(PurchaseOrder.po_id)):
        open_pos[po.material_id].append(po)
    vendors = {v.vendor_id: v for v in db.scalars(select(Vendor))}

    result = []
    for m in materials:
        rows = balances.get(m.material_id, [])
        compatible = [b for b in rows if b.unit == m.unit]
        on_hand = sum((b.on_hand_qty for b in compatible), ZERO)
        inbound = _inbound_for(open_pos.get(m.material_id, []), m.unit, vendors, as_of)
        known = sum((p.outstanding_quantity or ZERO for p in inbound if p.outstanding_known), ZERO)
        unknown = any(not p.outstanding_known for p in inbound)
        c = classify(on_hand, m.reorder_level, known, unknown)
        pv = vendors.get(m.preferred_vendor_id or "")
        result.append(MaterialStockPosition(
            material_id=m.material_id, name=m.name, unit=m.unit,
            preferred_vendor=Ref(id=pv.vendor_id, name=pv.name, status=pv.status) if pv else None,
            has_inventory_record=bool(compatible), on_hand=on_hand,
            material_reorder_level=m.reorder_level,
            below_reorder=c.status is not CoverageStatus.SUFFICIENT, shortfall=c.shortfall,
            known_inbound_quantity=known, unknown_inbound_exists=unknown,
            coverage_status=c.status, shortfall_after_known_inbound=c.shortfall_after_known_inbound,
            remaining_shortfall=c.remaining_shortfall, partially_covered=c.partially_covered,
            warehouses=[_wh(b, m.unit) for b in rows], inbound_purchase_orders=inbound,
            excluded_incompatible_unit_rows=[b.inventory_id for b in rows if b.unit != m.unit],
            explanation=_explain(m, on_hand, c, known, inbound, bool(compatible),
                                 [b.inventory_id for b in rows if b.unit != m.unit])))
    return result


def summarise(positions: list[MaterialStockPosition]) -> LowStockSummary:
    def ids(s: CoverageStatus) -> list[str]:
        return [p.material_id for p in positions if p.coverage_status is s]

    return LowStockSummary(
        materials_evaluated=len(positions),
        below_reorder=[p.material_id for p in positions if p.below_reorder],
        uncovered=ids(CoverageStatus.BELOW_REORDER_UNCOVERED),
        covered_by_known_inbound=ids(CoverageStatus.BELOW_REORDER_COVERED_BY_INBOUND),
        inbound_unconfirmed=ids(CoverageStatus.BELOW_REORDER_INBOUND_UNCONFIRMED),
        sufficient=ids(CoverageStatus.SUFFICIENT))


def low_stock_report(db: Session, ctx: AuthContext, *, as_of: date,
                     include_sufficient: bool = False) -> LowStockReport:
    positions = material_positions(db, ctx, as_of=as_of)
    disclosures = [TS01_DISCLOSURE]
    if any(p.excluded_incompatible_unit_rows for p in positions):
        disclosures.append("Some warehouse rows use a different unit from the material master "
                           "and were excluded from on-hand totals (no unit conversion is defined).")
    return LowStockReport(
        as_of=as_of, rule=BR05_RULE, summary=summarise(positions),
        materials=positions if include_sufficient else [p for p in positions if p.below_reorder],
        disclosures=disclosures)


# ---- balances ---------------------------------------------------------------------------

def _item_names(db: Session) -> tuple[dict[str, RawMaterial], dict[str, Product]]:
    return ({m.material_id: m for m in db.scalars(select(RawMaterial))},
            {p.sku: p for p in db.scalars(select(Product))})


def _balance_out(b: InventoryBalance, mats: dict[str, RawMaterial],
                 prods: dict[str, Product]) -> dict:
    if b.item_type == "RAW_MATERIAL":
        m = mats.get(b.material_id or "")
        item = Ref(id=b.material_id or "", name=m.name if m else (b.source_item_name or ""))
        mat_level = m.reorder_level if m else None
    else:
        p = prods.get(b.sku or "")
        item = Ref(id=b.sku or "", name=p.product_name if p else (b.source_item_name or ""),
                   status=p.status if p else None)
        mat_level = None
    return dict(
        inventory_id=b.inventory_id, item_type=b.item_type, item=item, warehouse=b.warehouse,
        unit=b.unit, on_hand_qty=b.on_hand_qty, target_stock_qty=b.target_stock_qty,
        warehouse_reorder_level=b.warehouse_reorder_level,
        below_warehouse_reorder=(b.on_hand_qty < b.warehouse_reorder_level)
        if b.warehouse_reorder_level is not None else None,
        material_reorder_level=mat_level, source_last_updated=b.source_last_updated,
        record_source=b.record_source)


def list_balances(db: Session, ctx: AuthContext, *, item_type: str | None = None,
                  warehouse: str | None = None, q: str | None = None, limit: int = 100,
                  offset: int = 0) -> Page[InventoryBalanceOut]:
    require(db, ctx, Permission.INVENTORY_READ, resource="inventory.balances")
    stmt = select(InventoryBalance)
    if item_type:
        stmt = stmt.where(InventoryBalance.item_type == item_type)
    if warehouse:
        stmt = stmt.where(InventoryBalance.warehouse == warehouse)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(InventoryBalance.inventory_id.ilike(like),
                              InventoryBalance.material_id.ilike(like),
                              InventoryBalance.sku.ilike(like),
                              InventoryBalance.source_item_name.ilike(like)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    limit = min(limit, MAX_PAGE)
    rows = db.scalars(stmt.order_by(InventoryBalance.item_type.desc(), InventoryBalance.inventory_id)
                      .limit(limit).offset(offset)).all()
    mats, prods = _item_names(db)
    return Page[InventoryBalanceOut](
        items=[InventoryBalanceOut(**_balance_out(b, mats, prods)) for b in rows],
        total=total, limit=limit, offset=offset)


def get_balance(db: Session, ctx: AuthContext, inventory_id: str) -> InventoryBalanceDetail:
    require(db, ctx, Permission.INVENTORY_READ, resource="inventory.balance")
    b = db.get(InventoryBalance, inventory_id)
    if b is None:
        raise not_found("inventory_balance", inventory_id)
    mats, prods = _item_names(db)
    moves = db.scalars(select(InventoryMovement).where(InventoryMovement.inventory_id == inventory_id)
                       .order_by(InventoryMovement.occurred_at, InventoryMovement.movement_id)).all()
    return InventoryBalanceDetail(
        **_balance_out(b, mats, prods),
        movements=[MovementOut(
            movement_id=mv.movement_id, movement_type=mv.movement_type,
            quantity_delta=mv.quantity_delta, balance_after=mv.balance_after,
            effective_date=mv.effective_date, reference_type=mv.reference_type,
            reference_id=mv.reference_id, actor_type=mv.actor_type,
            actor_employee_id=mv.actor_employee_id, reason=mv.reason,
            occurred_at=mv.occurred_at, record_source=mv.record_source) for mv in moves])


def _totals(groups: dict[str, dict[str, Decimal]], counts: dict[str, int]) -> list[UnitTotals]:
    return [UnitTotals(key=k, balance_rows=counts[k],
                       totals=[QtyByUnit(unit=u, quantity=q) for u, q in sorted(v.items())])
            for k, v in sorted(groups.items())]


def finished_goods_positions(db: Session, ctx: AuthContext) -> list[FinishedGoodPosition]:
    require(db, ctx, Permission.INVENTORY_READ, resource="inventory.finished_goods")
    rows: dict[str, list[InventoryBalance]] = defaultdict(list)
    for b in db.scalars(select(InventoryBalance).where(InventoryBalance.sku.is_not(None))
                        .order_by(InventoryBalance.warehouse)):
        rows[b.sku or ""].append(b)
    out = []
    for p in db.scalars(select(Product).order_by(Product.sku)):
        bs = rows.get(p.sku, [])
        per_unit: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for b in bs:
            per_unit[b.unit] += b.on_hand_qty
        whs = [_wh(b, b.unit) for b in bs]
        flags = [w.below_warehouse_reorder for w in whs if w.below_warehouse_reorder is not None]
        out.append(FinishedGoodPosition(
            sku=p.sku, product_name=p.product_name, product_status=p.status,
            has_inventory_record=bool(bs),
            on_hand=[QtyByUnit(unit=u, quantity=q) for u, q in sorted(per_unit.items())],
            warehouses=whs, below_warehouse_reorder=any(flags) if flags else None))
    return out


def inventory_summary(db: Session, ctx: AuthContext, *, as_of: date) -> InventorySummary:
    require(db, ctx, Permission.INVENTORY_READ, resource="inventory.summary")
    by_type: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    by_wh: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    type_n: dict[str, int] = defaultdict(int)
    wh_n: dict[str, int] = defaultdict(int)
    for b in db.scalars(select(InventoryBalance)):
        by_type[b.item_type][b.unit] += b.on_hand_qty
        by_wh[b.warehouse][b.unit] += b.on_hand_qty
        type_n[b.item_type] += 1
        wh_n[b.warehouse] += 1
    return InventorySummary(
        as_of=as_of, by_item_type=_totals(by_type, type_n), by_warehouse=_totals(by_wh, wh_n),
        raw_materials=summarise(material_positions(db, ctx, as_of=as_of)),
        finished_goods=finished_goods_positions(db, ctx),
        note="Totals are reported per unit of measure; quantities in different units "
             "(e.g. KG, PCS, ROLL) are never added together.")
