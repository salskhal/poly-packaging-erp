"""M2 inventory: D1 reorder classification, TS01 and dynamic behaviour."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.schemas.inventory import CoverageStatus as CS
from app.services import inventory
from app.services.inventory import classify
from tests.conftest import login, make_ctx

pytestmark = pytest.mark.usefixtures("clean_seed")
AS_OF = date(2026, 12, 5)
CTX = make_ctx("EMP003", "MANAGER")


# ---- pure classification ---------------------------------------------------------------

@pytest.mark.parametrize("on_hand,reorder,known,unknown,status,remaining,partial", [
    (D("250"), D("250"), D("0"), False, CS.SUFFICIENT, D("0"), False),          # exact boundary
    (D("251"), D("250"), D("0"), True, CS.SUFFICIENT, D("0"), False),           # unknown irrelevant
    (D("249.999"), D("250"), D("0"), False, CS.BELOW_REORDER_UNCOVERED, D("0.001"), False),
    (D("100"), D("250"), D("150"), False, CS.BELOW_REORDER_COVERED_BY_INBOUND, D("0"), False),  # exact cover
    (D("100"), D("250"), D("400"), True, CS.BELOW_REORDER_COVERED_BY_INBOUND, D("0"), False),
    (D("100"), D("250"), D("100"), False, CS.BELOW_REORDER_UNCOVERED, D("50"), True),  # partial
    (D("100"), D("250"), D("100"), True, CS.BELOW_REORDER_INBOUND_UNCONFIRMED, None, True),
    (D("0"), D("250"), D("0"), True, CS.BELOW_REORDER_INBOUND_UNCONFIRMED, None, False),
])
def test_classify(on_hand, reorder, known, unknown, status, remaining, partial) -> None:
    c = classify(on_hand, reorder, known, unknown)
    assert (c.status, c.remaining_shortfall, c.partially_covered) == (status, remaining, partial)
    assert c.shortfall == max(reorder - on_hand, D("0"))


# ---- TS01 on the supplied dataset ------------------------------------------------------

def _independent_expectation(s) -> dict[str, str]:  # type: ignore[no-untyped-def]
    """Re-derive D1 straight from SQL, without the service code."""
    rows = s.execute(text("""
        SELECT m.material_id, m.reorder_level,
               COALESCE((SELECT sum(b.on_hand_qty) FROM inventory_balances b
                         WHERE b.material_id = m.material_id AND b.unit = m.unit), 0) AS on_hand,
               COALESCE((SELECT sum(p.quantity - p.quantity_received) FROM purchase_orders p
                         WHERE p.material_id = m.material_id AND p.status IN ('Open','Partially Received')
                           AND p.quantity_received IS NOT NULL AND p.unit = m.unit), 0) AS known,
               EXISTS (SELECT 1 FROM purchase_orders p WHERE p.material_id = m.material_id
                         AND p.status IN ('Open','Partially Received')
                         AND (p.quantity_received IS NULL OR p.unit <> m.unit)) AS unknown
        FROM raw_materials m""")).all()
    out = {}
    for mid, reorder, on_hand, known, unknown in rows:
        if on_hand >= reorder:
            out[mid] = "SUFFICIENT"
        elif on_hand + known >= reorder:
            out[mid] = "COVERED"
        elif unknown:
            out[mid] = "UNCONFIRMED"
        else:
            out[mid] = "UNCOVERED"
    return out


def test_ts01_approved_interpretation(owner_session) -> None:
    rep = inventory.low_stock_report(owner_session, CTX, as_of=AS_OF, include_sufficient=True)
    s = rep.summary
    # The approved expected results (D1)...
    assert s.below_reorder == ["RM001", "RM002", "RM003", "RM004", "RM006"]
    assert s.uncovered == ["RM002", "RM004", "RM006"]          # TS01 action list
    assert s.covered_by_known_inbound == ["RM003"]
    assert s.inbound_unconfirmed == ["RM001"]
    assert s.sufficient == ["RM005"]
    # ...agree with an independent computation from the raw records.
    ind = _independent_expectation(owner_session)
    short = {CS.SUFFICIENT: "SUFFICIENT", CS.BELOW_REORDER_COVERED_BY_INBOUND: "COVERED",
             CS.BELOW_REORDER_INBOUND_UNCONFIRMED: "UNCONFIRMED", CS.BELOW_REORDER_UNCOVERED: "UNCOVERED"}
    assert {p.material_id: short[p.coverage_status] for p in rep.materials} == ind
    assert any("TS01" in d for d in rep.disclosures)


def test_ts01_structured_fields(owner_session) -> None:
    pos = {p.material_id: p for p in inventory.material_positions(owner_session, CTX, as_of=AS_OF)}
    rm1, rm2, rm3 = pos["RM001"], pos["RM002"], pos["RM003"]
    assert (rm1.on_hand, rm1.material_reorder_level, rm1.shortfall) == (D("4200"), D("5000"), D("800"))
    assert rm1.known_inbound_quantity == 0 and rm1.unknown_inbound_exists
    assert rm1.remaining_shortfall is None and rm1.shortfall_after_known_inbound == D("800")
    po101 = rm1.inbound_purchase_orders[0]
    assert po101.po_id == "PO-2026-101" and po101.received_quantity is None
    assert po101.outstanding_quantity is None and not po101.outstanding_known
    assert "PO-2026-101" in rm1.explanation and "cannot be determined" in rm1.explanation
    assert (rm2.shortfall, rm2.remaining_shortfall, rm2.known_inbound_quantity) == (D("2150"), D("2150"), 0)
    assert rm3.known_inbound_quantity == D("200") and rm3.remaining_shortfall == 0


def test_material_and_warehouse_thresholds_are_separate(owner_session) -> None:
    pos = {p.material_id: p for p in inventory.material_positions(owner_session, CTX, as_of=AS_OF)}
    rm4 = pos["RM004"]  # 95 KG: below material level 200, above warehouse minimum 60
    assert rm4.below_reorder is True and rm4.material_reorder_level == D("200")
    assert [(w.warehouse_reorder_level, w.below_warehouse_reorder) for w in rm4.warehouses] == [(D("60"), False)]
    rm2 = pos["RM002"]  # 850 KG: below both (3000 material, 1000 warehouse)
    assert rm2.warehouses[0].below_warehouse_reorder is True
    page = inventory.list_balances(owner_session, CTX, item_type="RAW_MATERIAL")
    inv4 = next(i for i in page.items if i.inventory_id == "INV004")
    assert (inv4.warehouse_reorder_level, inv4.material_reorder_level) == (D("60"), D("200"))
    fg = next(i for i in inventory.list_balances(owner_session, CTX, item_type="FINISHED_GOOD").items
              if i.inventory_id == "INV008")
    assert fg.material_reorder_level is None and fg.below_warehouse_reorder is False


# ---- dynamic behaviour -----------------------------------------------------------------

def _status(s, mid: str):  # type: ignore[no-untyped-def]
    return next(p for p in inventory.material_positions(s, CTX, as_of=AS_OF) if p.material_id == mid)


def _exec(s, sql: str, **p) -> None:  # type: ignore[no-untyped-def]
    s.execute(text(sql), p)
    s.flush()


def test_stock_change_moves_classification_and_respects_boundary(owner_session) -> None:
    s = owner_session
    _exec(s, "UPDATE inventory_balances SET on_hand_qty = 2999.999 WHERE inventory_id = 'INV002'")
    assert _status(s, "RM002").coverage_status is CS.BELOW_REORDER_UNCOVERED
    _exec(s, "UPDATE inventory_balances SET on_hand_qty = 3000 WHERE inventory_id = 'INV002'")
    p = _status(s, "RM002")
    assert p.coverage_status is CS.SUFFICIENT and not p.below_reorder and p.shortfall == 0
    _exec(s, "UPDATE raw_materials SET reorder_level = 600 WHERE material_id = 'RM005'")
    assert _status(s, "RM005").coverage_status is CS.BELOW_REORDER_UNCOVERED


def test_multiple_warehouses_and_incompatible_units(owner_session) -> None:
    s = owner_session
    _exec(s, "INSERT INTO inventory_balances (inventory_id, item_type, material_id, warehouse, unit, "
             "on_hand_qty, record_source) VALUES ('INV-T1', 'RAW_MATERIAL', 'RM002', 'WH-B', 'KG', "
             "1000, 'application'), ('INV-T2', 'RAW_MATERIAL', 'RM002', 'WH-FG', 'ROLL', 9999, "
             "'application')")
    p = _status(s, "RM002")
    assert p.on_hand == D("1850")  # 850 + 1000 KG; the ROLL row is not added
    assert p.excluded_incompatible_unit_rows == ["INV-T2"]
    assert [w.warehouse for w in p.warehouses] == ["WH-A", "WH-B", "WH-FG"]
    assert p.coverage_status is CS.BELOW_REORDER_UNCOVERED
    _exec(s, "UPDATE inventory_balances SET on_hand_qty = 2150 WHERE inventory_id = 'INV-T1'")
    assert _status(s, "RM002").coverage_status is CS.SUFFICIENT  # 850 + 2150 = 3000
    summary = inventory.inventory_summary(s, CTX, as_of=AS_OF)
    raw = next(t for t in summary.by_item_type if t.key == "RAW_MATERIAL")
    assert {t.unit for t in raw.totals} == {"KG", "ROLL"}  # reported separately, never summed


def _add_po(s, po_id: str, material: str, qty: str, received: str | None,  # type: ignore[no-untyped-def]
            status: str = "Open", unit: str = "KG") -> None:
    basis = "not_recorded_in_source" if received is None else "derived_from_status"
    _exec(s, "INSERT INTO purchase_orders (po_id, po_date, vendor_id, material_id, quantity, unit, "
             "total_value_aed, quantity_received, quantity_received_basis, status, expected_delivery, "
             "record_source) VALUES (:id, '2026-12-01', 'VEND001', :m, :q, :u, 0, :r, :b, :st, "
             "'2026-12-20', 'source_workbook')",
          id=po_id, m=material, q=qty, u=unit, r=received, b=basis, st=status)


def test_partial_then_full_known_inbound_cover(owner_session) -> None:
    s = owner_session
    _add_po(s, "PO-T-1", "RM002", "1000", "0")
    p = _status(s, "RM002")
    assert p.coverage_status is CS.BELOW_REORDER_UNCOVERED and p.partially_covered
    assert (p.known_inbound_quantity, p.remaining_shortfall) == (D("1000"), D("1150"))
    assert "covers part of it" in p.explanation
    _add_po(s, "PO-T-2", "RM002", "1500", "300", status="Partially Received")
    p = _status(s, "RM002")
    assert p.known_inbound_quantity == D("2200")
    assert p.coverage_status is CS.BELOW_REORDER_COVERED_BY_INBOUND and p.remaining_shortfall == 0


def test_unknown_inbound_and_incompatible_po_unit(owner_session) -> None:
    s = owner_session
    _add_po(s, "PO-T-3", "RM004", "500", None, status="Partially Received")
    p = _status(s, "RM004")
    assert p.coverage_status is CS.BELOW_REORDER_INBOUND_UNCONFIRMED and p.remaining_shortfall is None
    _add_po(s, "PO-T-4", "RM006", "100", "0", unit="ROLL")  # cannot be converted to KG
    p = _status(s, "RM006")
    assert p.known_inbound_quantity == 0 and p.unknown_inbound_exists
    assert p.inbound_purchase_orders[0].unknown_reason.startswith("purchase order unit ROLL")


def test_reconciled_po101_and_cancelled_po102(owner_session) -> None:
    s = owner_session
    _exec(s, "UPDATE purchase_orders SET quantity_received = 2000, quantity_received_basis = "
             "'goods_receipts' WHERE po_id = 'PO-2026-101'")
    p = _status(s, "RM001")  # 4200 + 3000 outstanding >= 5000
    assert p.coverage_status is CS.BELOW_REORDER_COVERED_BY_INBOUND
    _exec(s, "UPDATE purchase_orders SET status = 'Cancelled' WHERE po_id = 'PO-2026-102'")
    p = _status(s, "RM003")
    assert p.coverage_status is CS.BELOW_REORDER_UNCOVERED and p.inbound_purchase_orders == []


def test_finished_goods_and_missing_inventory_record(owner_session) -> None:
    fgs = {f.sku: f for f in inventory.finished_goods_positions(owner_session, CTX)}
    assert fgs["SKU005"].has_inventory_record is False and fgs["SKU005"].on_hand == []
    assert fgs["SKU004"].on_hand[0].unit == "ROLL"
    assert fgs["SKU002"].below_warehouse_reorder is False  # 6200 >= 2500


def test_low_stock_http_and_decimal_strings(client: TestClient, pin_clock) -> None:
    pin_clock("2026-12-05T09:00:00+04:00")
    login(client, "ravi@polypack.example")
    body = client.get("/api/reports/low-stock").json()
    assert body["summary"]["uncovered"] == ["RM002", "RM004", "RM006"]
    rm1 = next(m for m in body["materials"] if m["material_id"] == "RM001")
    assert rm1["remaining_shortfall"] is None and rm1["on_hand"] == "4200.000"
    assert rm1["coverage_status"] == "BELOW_REORDER_INBOUND_UNCONFIRMED"
    assert "RM005" not in {m["material_id"] for m in body["materials"]}
    full = client.get("/api/reports/low-stock?include_sufficient=true").json()
    assert len(full["materials"]) == 6
