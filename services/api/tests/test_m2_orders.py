"""M2 sales and purchase order intelligence: TS05, BR07 indicators, date and
time-zone behaviour, unknown historical PO quantities."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.services import sales
from tests.conftest import login, make_ctx

pytestmark = pytest.mark.usefixtures("clean_seed")
CTX = make_ctx("EMP006", "EMPLOYEE", "SALES")


def _attention(s, as_of: date) -> dict[str, object]:  # type: ignore[no-untyped-def]
    rep = sales.orders_requiring_attention(s, CTX, as_of=as_of, timezone="Asia/Dubai")
    return {o.so_id: o.attention for o in rep.orders}


@pytest.mark.parametrize("as_of", [date(2026, 12, 4), date(2026, 12, 5)])
def test_ts05_delayed_or_blocked_orders(owner_session, as_of: date) -> None:
    att = _attention(owner_session, as_of)
    assert set(att) == {"SO-2026-202", "SO-2026-204"}
    a204, a202 = att["SO-2026-204"], att["SO-2026-202"]
    assert a204.level.value == "BLOCKED" and a204.is_blocked and not a204.is_overdue
    assert {"CUSTOMER_ON_HOLD", "ORDER_ON_HOLD"} <= {r.code for r in a204.reasons}
    assert a202.level.value == "AT_RISK" and not a202.is_blocked and not a202.is_overdue
    codes = {r.code for r in a202.reasons}
    assert "PENDING_INVENTORY" in codes and "FINISHED_GOODS_SHORTFALL" in codes
    shortfall = next(r for r in a202.reasons if r.code == "FINISHED_GOODS_SHORTFALL")
    assert "6,200 PCS on hand against 8,000 ordered" in shortfall.message


def test_clock_advance_makes_so203_overdue_and_keeps_categories_distinct(owner_session) -> None:
    att = _attention(owner_session, date(2026, 12, 6))
    assert set(att) == {"SO-2026-202", "SO-2026-203", "SO-2026-204"}
    a203 = att["SO-2026-203"]
    assert a203.level.value == "DELAYED" and a203.is_overdue and not a203.is_blocked
    assert [r.code for r in a203.reasons] == ["OVERDUE_DELIVERY"]
    assert "1 day(s) ago" in a203.reasons[0].message
    # 2026-12-09: MO-2026-302 (target 12-08, Planned) is behind schedule -> SO-202 delayed
    att = _attention(owner_session, date(2026, 12, 9))
    assert att["SO-2026-202"].level.value == "DELAYED"
    assert "PRODUCTION_BEHIND_SCHEDULE" in {r.code for r in att["SO-2026-202"].reasons}
    # 2026-12-16: SO-204 is both blocked and overdue, reported as two distinct facts
    a204 = _attention(owner_session, date(2026, 12, 16))["SO-2026-204"]
    assert a204.is_blocked and a204.is_overdue and a204.level.value == "BLOCKED"


def test_attention_follows_record_changes(owner_session) -> None:
    s = owner_session
    s.execute(text("UPDATE sales_orders SET status = 'Dispatched' WHERE so_id = 'SO-2026-203'"))
    s.execute(text("UPDATE customers SET status = 'Active' WHERE customer_id = 'CUST005'"))
    s.flush()
    att = _attention(s, date(2026, 12, 6))
    assert "SO-2026-203" not in att  # dispatched orders never need attention
    codes = {r.code for r in att["SO-2026-204"].reasons}
    assert "CUSTOMER_ON_HOLD" not in codes and "ORDER_ON_HOLD" in codes
    s.execute(text("UPDATE inventory_balances SET on_hand_qty = 8000 WHERE inventory_id = 'INV008'"))
    s.flush()
    codes = {r.code for r in _attention(s, date(2026, 12, 5))["SO-2026-202"].reasons}
    assert codes == {"PENDING_INVENTORY"}  # stock now sufficient; recorded status remains


def test_hold_indicators_and_no_release_endpoint(client: TestClient, pin_clock) -> None:
    pin_clock("2026-12-05T09:00:00+04:00")
    login(client, "karan@polypack.example")
    so = client.get("/api/sales-orders/SO-2026-204").json()
    hold = so["hold"]
    assert hold["customer_on_hold"] and hold["order_on_hold"] and hold["product_on_hold"]
    assert hold["review_required"] is True and hold["release_available"] is False
    assert "BR07" in hold["note"]
    assert so["finished_goods_on_hand"] is None  # no inventory record, not zero
    # No release endpoint exists in M2 (BR07 enforcement is M3, server-side).
    for path in ("/api/sales-orders/SO-2026-204/release", "/api/sales-orders/SO-2026-204"):
        r = client.post(path, headers={"Origin": "http://localhost:3000"})
        assert r.status_code in (403, 404, 405)
    normal = client.get("/api/sales-orders/SO-2026-201").json()
    assert normal["hold"]["review_required"] is False and normal["attention"]["level"] == "NONE"


@pytest.mark.parametrize("instant,overdue", [
    ("2026-12-05T19:59:59+00:00", False),  # 23:59:59 in Dubai on 12-05
    ("2026-12-05T20:00:00+00:00", True),   # 00:00 in Dubai on 12-06
])
def test_business_timezone_decides_the_date(client: TestClient, pin_clock, instant: str, overdue: bool) -> None:
    pin_clock(instant)
    login(client, "meera@polypack.example")
    rep = client.get("/api/reports/orders-requiring-attention").json()
    assert ("SO-2026-203" in {o["so_id"] for o in rep["orders"]}) is overdue
    assert rep["business_timezone"] == "Asia/Dubai"


def test_attention_only_filter_and_pagination(client: TestClient, pin_clock) -> None:
    pin_clock("2026-12-05T09:00:00+04:00")
    login(client, "meera@polypack.example")
    page = client.get("/api/sales-orders?attention_only=true&limit=1").json()
    assert page["total"] == 2 and len(page["items"]) == 1
    nxt = client.get("/api/sales-orders?attention_only=true&limit=1&offset=1").json()
    assert {page["items"][0]["so_id"], nxt["items"][0]["so_id"]} == {"SO-2026-202", "SO-2026-204"}
    full = client.get("/api/sales-orders").json()
    assert [i["so_id"] for i in full["items"]] == ["SO-2026-204", "SO-2026-203", "SO-2026-202",
                                                    "SO-2026-201"]  # stable ordering
    assert client.get("/api/sales-orders?limit=0").status_code == 422
    assert client.get("/api/sales-orders?limit=201").status_code == 422


# ---- purchase orders ---------------------------------------------------------------------

def test_pending_purchase_orders_and_unknown_received_quantity(client: TestClient, pin_clock) -> None:
    pin_clock("2026-12-05T09:00:00+04:00")
    login(client, "nadia@polypack.example")
    rep = client.get("/api/reports/pending-purchase-orders").json()
    by_id = {o["po_id"]: o for o in rep["orders"]}
    assert set(by_id) == {"PO-2026-101", "PO-2026-102"}
    po101, po102 = by_id["PO-2026-101"], by_id["PO-2026-102"]
    assert po101["quantity_received"] is None and po101["outstanding_quantity"] is None
    assert po101["outstanding_known"] is False and "D9" in po101["receipt_note"]
    assert po102["quantity_received"] == "0.000" and po102["outstanding_quantity"] == "200.000"
    assert (rep["open_count"], rep["partially_received_count"], rep["unknown_outstanding_count"]) == (1, 1, 1)
    assert rep["overdue_count"] == 0
    inbound = {m["material"]["id"]: m for m in rep["inbound_by_material"]}
    assert inbound["RM001"]["unknown_outstanding_po_ids"] == ["PO-2026-101"]
    assert inbound["RM001"]["known_outstanding_quantity"] == "0"
    assert inbound["RM003"]["known_outstanding_quantity"] == "200.000"


def test_purchase_order_overdue_depends_on_date(client: TestClient, pin_clock) -> None:
    pin_clock("2026-12-09T09:00:00+04:00")  # pin before login: sessions expire on the app clock
    login(client, "nadia@polypack.example")
    po = client.get("/api/purchase-orders/PO-2026-102").json()
    assert po["overdue"] is True and po["days_overdue"] == 1
    assert client.get("/api/purchase-orders/PO-2026-103").json()["overdue"] is False  # received
    overdue = client.get("/api/purchase-orders?overdue_only=true").json()
    assert [i["po_id"] for i in overdue["items"]] == ["PO-2026-102"]
    pin_clock("2026-12-08T09:00:00+04:00")
    login(client, "nadia@polypack.example")
    assert client.get("/api/purchase-orders/PO-2026-102").json()["overdue"] is False


def test_detail_not_found_envelope(client: TestClient) -> None:
    login(client, "nadia@polypack.example")
    for path in ("/api/purchase-orders/PO-0000-000", "/api/sales-orders/NOPE",
                 "/api/customers/NOPE", "/api/inventory/NOPE", "/api/production-orders/NOPE",
                 "/api/raw-materials/NOPE", "/api/products/NOPE", "/api/vendors/NOPE",
                 "/api/employees/NOPE"):
        r = client.get(path)
        assert r.status_code == 404, path
        err = r.json()["error"]
        assert err["code"] == "NOT_FOUND" and err["correlation_id"] == r.headers["X-Request-ID"]


def test_production_status_report(owner_session) -> None:
    rep = sales.production_status(owner_session, CTX, as_of=date(2026, 12, 9))
    assert rep.counts_by_status == {"Completed": 1, "In Progress": 1, "Planned": 1}
    assert rep.behind_schedule == ["MO-2026-302"]
    assert rep.planned_quantity_by_status["Planned"][0].quantity == D("8000")
