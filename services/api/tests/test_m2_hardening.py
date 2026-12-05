"""Regression tests for defects found by the independent M2 validation review:
input edge cases that produced 500s, the read-only route surface, the shared
hold predicate and money formatting."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.services import sales
from tests.conftest import login, make_ctx

pytestmark = pytest.mark.usefixtures("clean_seed")
SALES_CTX = make_ctx("EMP006", "EMPLOYEE", "SALES")


@pytest.mark.parametrize("month", ["9999-12", "0001-01", "1999-12", "2101-01", "0000-01"])
def test_out_of_range_months_are_422_not_500(client: TestClient, month: str) -> None:
    login(client, "meera@polypack.example")
    r = client.get(f"/api/reports/monthly-sales?month={month}")
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize("month", ["2000-01", "2100-12"])
def test_range_boundary_months_are_accepted(client: TestClient, month: str) -> None:
    login(client, "meera@polypack.example")
    r = client.get(f"/api/reports/monthly-sales?month={month}")
    assert r.status_code == 200 and r.json()["current"]["month"] == month


@pytest.mark.parametrize("path", [
    "/api/customers?offset=99999999999999999999",
    "/api/customers?offset=1000001",
    "/api/customers/CUST005%00",
    "/api/customers?q=a%00b",
    "/api/sales-orders?status=On%00Hold",
])
def test_hostile_inputs_are_rejected_cleanly(client: TestClient, path: str) -> None:
    login(client, "meera@polypack.example")
    r = client.get(path)
    assert r.status_code == 422, (path, r.status_code)
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


# The only state-changing operations the API may serve. Adding a route means adding it here
# deliberately, together with its authorisation, CSRF and audit tests (test_m3_security).
ALLOWED_MUTATIONS = {
    "/api/auth/login",
    "/api/auth/logout",
    "/api/purchase-requests",
    "/api/purchase-requests/preview",  # non-committing evaluation
    "/api/purchase-requests/{pr_id}/cancel",
    "/api/approvals/{step_id}/decision",
    "/api/purchase-orders/{po_id}/receipts",
    "/api/sales-orders/{so_id}/hold-review",
    "/api/sales-orders/{so_id}/release",
    "/api/notifications/{notification_id}/read",
    "/api/assistant/conversations",
    "/api/assistant/conversations/{conversation_id}/messages",
    "/api/assistant/conversations/{conversation_id}/confirm",
    "/api/assistant/conversations/{conversation_id}/cancel",
}


def test_only_allowlisted_routes_change_data(client: TestClient) -> None:
    """Walks every registered route and the served OpenAPI document: nothing outside the
    allowlist accepts a non-GET method, and none can create a purchase order directly."""
    def walk(routes):  # type: ignore[no-untyped-def]
        for r in routes:
            inner = getattr(r, "original_router", None)  # FastAPI wraps included routers
            if inner is not None:
                yield from walk(inner.routes)
            elif isinstance(r, APIRoute):
                yield r

    routes = list(walk(client.app.routes))  # type: ignore[attr-defined]
    writes = [(r.path, m) for r in routes for m in r.methods - {"GET", "HEAD"}]
    assert len(writes) == len(ALLOWED_MUTATIONS)
    assert {m for _, m in writes} == {"POST"}
    spec = client.get("/api/openapi.json").json()["paths"]
    served = {(p, m) for p, ops in spec.items() for m in ops if m != "get"}
    assert served == {(p, "post") for p in ALLOWED_MUTATIONS}
    assert ("/api/purchase-orders", "post") not in served
    assert len([p for p, ops in spec.items() if "get" in ops]) >= 32


def _insert_so(s, so_id: str, sku: str, day: str, total: str, *,  # type: ignore[no-untyped-def]
               review: str | None = None) -> None:
    s.execute(text("INSERT INTO sales_orders (so_id, order_date, customer_id, sku, quantity, unit, "
                   "unit_price_aed, total_value_aed, status, requested_delivery, record_source) "
                   "VALUES (:i, :d, 'CUST001', :k, 1, 'PCS', :t, :t, 'In Production', "
                   "'2026-12-30', 'application')"), {"i": so_id, "d": day, "k": sku, "t": total})
    if review:
        s.execute(text("UPDATE sales_orders SET hold_review_decision = :r, hold_reviewed_by = "
                       "'EMP003', hold_reviewed_at = now(), hold_review_reason = 'test', "
                       "hold_reviewed_snapshot = :i || ':' || hold_revision || '|CUST001:' || "
                       "(SELECT hold_revision FROM customers WHERE customer_id = 'CUST001') || "
                       "'|' || sku || ':' || (SELECT hold_revision FROM products p "
                       "WHERE p.sku = sales_orders.sku) WHERE so_id = :i"),
                  {"r": review, "i": so_id})
    s.flush()


def test_product_hold_is_on_hold_in_both_attention_and_monthly_sales(owner_session) -> None:
    s, d = owner_session, date(2026, 12, 5)
    s.execute(text("UPDATE products SET status = 'On Hold' WHERE sku = 'SKU001'"))
    _insert_so(s, "SO-TST-901", "SKU001", "2026-10-03", "100.00")
    att = {o.so_id: o.attention for o in sales.evaluate_orders(s, SALES_CTX, as_of=d)}
    assert att["SO-TST-901"].is_blocked
    assert [r.code for r in att["SO-TST-901"].reasons if r.category == "BLOCKED"] == ["PRODUCT_ON_HOLD"]
    rep = sales.monthly_sales(s, SALES_CTX, as_of=d, timezone="Asia/Dubai", month="2026-10")
    assert rep.current.on_hold_order_count == 1 and str(rep.current.on_hold_value_aed) == "100.00"
    assert [o.on_hold for o in rep.orders if o.so_id == "SO-TST-901"] == [True]


def test_recorded_release_clears_hold_consistently(owner_session) -> None:
    s, d = owner_session, date(2026, 12, 5)
    s.execute(text("UPDATE products SET status = 'On Hold' WHERE sku = 'SKU001'"))
    _insert_so(s, "SO-TST-902", "SKU001", "2026-10-04", "50.00", review="Released")
    att = {o.so_id: o.attention for o in sales.evaluate_orders(s, SALES_CTX, as_of=d)}
    assert not att["SO-TST-902"].is_blocked
    rep = sales.monthly_sales(s, SALES_CTX, as_of=d, timezone="Asia/Dubai", month="2026-10")
    assert rep.current.on_hold_order_count == 0


def test_money_zero_keeps_two_decimals(client: TestClient) -> None:
    login(client, "meera@polypack.example")
    cur = client.get("/api/reports/monthly-sales?month=2026-01").json()["current"]
    assert cur["gross_order_intake_aed"] == "0.00" and cur["cancelled_value_aed"] == "0.00"
    assert cur["on_hold_value_aed"] == "0.00"
