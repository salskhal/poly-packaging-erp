"""Goods receipts, inventory ledger, reorder reclassification (BR05) and D9."""

from __future__ import annotations

from decimal import Decimal

import pytest

from tests.m3 import fail_inserts


def _code(r) -> str:  # type: ignore[no-untyped-def]
    return r.json()["error"]["code"]


def _approved_po(world, quantity: str = "2500") -> str:  # type: ignore[no-untyped-def]
    pr = world.ravi.request(quantity=quantity).json()["pr_id"]  # RM002, one stage
    return world.karan.decide(pr).json()["purchase_order_id"]


def _receive(actor, po: str, qty: str, inventory: str = "INV002", unit: str = "KG", **kw):  # type: ignore[no-untyped-def]
    return actor.post(f"/api/purchase-orders/{po}/receipts",
                      {"quantity": qty, "unit": unit, "inventory_id": inventory}, **kw)


def _position(world, material: str) -> dict:  # type: ignore[no-untyped-def]
    report = world.ravi.get("/api/reports/low-stock?include_sufficient=true").json()
    return next(m for m in report["materials"] if m["material_id"] == material)


def test_partial_then_full_receipt_updates_everything_together(world) -> None:
    assert _position(world, "RM002")["coverage_status"] == "BELOW_REORDER_UNCOVERED"
    po = _approved_po(world)
    assert world.stock("INV002") == Decimal("850")
    assert _position(world, "RM002")["coverage_status"] == "BELOW_REORDER_COVERED_BY_INBOUND"
    first = _receive(world.nadia, po, "1000.125")
    assert first.status_code == 200, first.text
    assert first.json() == {
        "receipt_id": 1, "po_id": po, "po_status": "Partially Received", "quantity": "1000.125",
        "unit": "KG", "quantity_received": "1000.125", "outstanding_quantity": "1499.875",
        "inventory_id": "INV002", "balance_after": "1850.125"}
    over = _receive(world.nadia, po, "1499.876")
    assert (over.status_code, _code(over)) == (409, "OVER_RECEIPT")
    last = _receive(world.nadia, po, "1499.875").json()
    assert last["po_status"] == "Received" and last["balance_after"] == "3350.000"
    assert _code(_receive(world.nadia, po, "1")) == "PO_NOT_RECEIVABLE"
    assert world.count("goods_receipts") == 2
    assert world.count("inventory_movements", "movement_type='GOODS_RECEIPT'") == 2
    assert world.ledger_mismatches() == []
    assert _position(world, "RM002")["coverage_status"] == "SUFFICIENT"  # M2 service, live data
    detail = world.nadia.get(f"/api/purchase-orders/{po}").json()
    assert [r["quantity"] for r in detail["goods_receipts"]] == ["1000.125", "1499.875"]
    assert detail["outstanding_quantity"] == "0.000" and detail["receiving"]["can_receive"] is False
    movements = world.nadia.get("/api/inventory/INV002").json()["movements"]
    assert [m["reference_id"] for m in movements if m["movement_type"] == "GOODS_RECEIPT"] == [po, po]
    actions = [a for (a,) in world.sql("SELECT action FROM audit_events")]
    assert actions.count("goods_receipt.posted") == 2 and actions.count("inventory.movement_recorded") == 2
    assert world.count("notifications", "recipient_employee_id='EMP001' AND notification_type='GOODS_RECEIVED'") == 2


def test_imported_open_po_can_be_received(world) -> None:
    r = _receive(world.karan, "PO-2026-102", "200", "INV003")
    assert r.status_code == 200 and r.json()["po_status"] == "Received"
    assert world.stock("INV003") == Decimal("380") and world.ledger_mismatches() == []


def test_unknown_historical_quantity_blocks_receipt_d9(world) -> None:
    r = _receive(world.nadia, "PO-2026-101", "100", "INV001")
    assert (r.status_code, _code(r)) == (409, "RECEIVED_QUANTITY_UNKNOWN")
    assert world.stock("INV001") == Decimal("4200") and world.count("goods_receipts") == 0
    assert world.one("SELECT quantity_received FROM purchase_orders WHERE po_id='PO-2026-101'") is None
    info = world.nadia.get("/api/purchase-orders/PO-2026-101").json()["receiving"]
    assert info["can_receive"] is False and "D9" in info["reason"]


@pytest.mark.parametrize(("qty", "inventory", "unit", "code"), [
    ("0", "INV002", "KG", "INVALID_QUANTITY"),
    ("-1", "INV002", "KG", "INVALID_QUANTITY"),
    ("1.0001", "INV002", "KG", "INVALID_QUANTITY"),
    ("1", "INV002", "PCS", "UNIT_MISMATCH"),
    ("1", "INV001", "KG", "INVALID_DESTINATION"),   # another material
    ("1", "INV007", "KG", "INVALID_DESTINATION"),   # finished goods
    ("1", "INV999", "KG", "INVALID_DESTINATION"),
])
def test_invalid_receipts_change_nothing(world, qty, inventory, unit, code) -> None:
    po = _approved_po(world)
    r = _receive(world.nadia, po, qty, inventory, unit)
    assert _code(r) == code, r.text
    assert world.count("goods_receipts") == 0 and world.stock("INV002") == Decimal("850")


@pytest.mark.parametrize("who", ["ravi", "laila", "imran", "meera"])
def test_receiving_scope_is_limited(world, who) -> None:
    """Seeing a PO is not enough: other departments and roles are refused (L6)."""
    po = _approved_po(world)
    actor = getattr(world, who)
    assert actor.get(f"/api/purchase-orders/{po}").json()["receiving"]["can_receive"] is False
    assert _receive(actor, po, "1").status_code == 403
    assert world.count("goods_receipts") == 0


def test_unknown_po_is_404(world) -> None:
    assert _receive(world.nadia, "PO-2026-999", "1").status_code == 404


# ---- rollback with real database faults -------------------------------------------------------

@pytest.mark.parametrize("table", ["inventory_movements", "audit_events", "notifications"])
def test_receipt_rolls_back_completely_on_failure(world, table) -> None:
    po = _approved_po(world)
    nadia = world.nadia
    undo = fail_inserts(world.owner, table)
    try:
        assert _receive(nadia, po, "100", key="fault-key-0001").status_code == 500
    finally:
        undo()
    assert world.count("goods_receipts") == 0
    assert world.count("inventory_movements", "movement_type='GOODS_RECEIPT'") == 0
    assert world.stock("INV002") == Decimal("850")
    assert world.one("SELECT quantity_received FROM purchase_orders WHERE po_id=:p", p=po) == 0
    assert world.count("idempotency_records", "idempotency_key='fault-key-0001'") == 0
    assert world.count("audit_events", "action='goods_receipt.posted'") == 0
    if table != "audit_events":
        assert world.count("audit_events", "action='transaction.failed' AND outcome='failed'") == 1
    # The same key can be retried once the fault is gone.
    assert _receive(nadia, po, "100", key="fault-key-0001").status_code == 200
    assert world.ledger_mismatches() == []


@pytest.mark.parametrize("table", ["purchase_orders", "audit_events", "outbound_messages"])
def test_final_approval_rolls_back_when_po_creation_fails(world, table) -> None:
    pr = world.ravi.request().json()["pr_id"]
    karan = world.karan
    undo = fail_inserts(world.owner, table)
    try:
        assert karan.decide(pr).status_code == 500
    finally:
        undo()
    assert world.one("SELECT status FROM purchase_requests WHERE pr_id=:p", p=pr) == "Pending Manager Approval"
    assert world.one("SELECT status FROM approval_steps WHERE pr_id=:p", p=pr) == "Pending"
    assert world.count("purchase_orders", f"purchase_request_id='{pr}'") == 0
    assert world.count("audit_events", "action='approval.approved'") == 0
    assert karan.decide(pr).status_code == 200  # recoverable; the PO number leaves a gap at most


def test_request_rolls_back_when_a_step_cannot_be_written(world) -> None:
    ravi = world.ravi
    undo = fail_inserts(world.owner, "approval_steps")
    try:
        assert ravi.request().status_code == 500
    finally:
        undo()
    assert world.count("purchase_requests") == 4 and world.count("notifications") == 0
