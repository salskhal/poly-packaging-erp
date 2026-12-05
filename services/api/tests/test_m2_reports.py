"""M2 business reporting: monthly order intake, receivables (TS06), derived
tasks, provenance and production-mode behaviour."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.services import finance, reports, sales
from tests.conftest import login, make_ctx, q

pytestmark = pytest.mark.usefixtures("clean_seed")
FIN = make_ctx("EMP004", "FINANCE", "FINANCE")


# ---- monthly sales (order intake) ----------------------------------------------------

def test_monthly_sales_pinned_clock(client: TestClient, pin_clock) -> None:
    pin_clock("2026-12-05T09:00:00+04:00")
    login(client, "meera@polypack.example")
    rep = client.get("/api/reports/monthly-sales").json()
    assert rep["metric"] == "order_intake" and "NOT invoiced" in rep["definition"]
    cur, prev = rep["current"], rep["previous"]
    assert cur["month"] == "2026-12" and rep["is_partial_month"] is True
    assert (cur["order_count"], cur["gross_order_intake_aed"]) == (1, "1375.00")
    assert (cur["on_hold_value_aed"], cur["order_intake_excluding_on_hold_aed"]) == ("1375.00", "0.00")
    assert prev["month"] == "2026-11" and prev["order_count"] == 3
    assert prev["gross_order_intake_aed"] == "11620.00"  # 5040 + 5440 + 1140
    assert [o["so_id"] for o in rep["orders"]] == ["SO-2026-204"] and rep["orders"][0]["on_hold"]
    nov = client.get("/api/reports/monthly-sales?month=2026-11").json()
    assert nov["is_partial_month"] is False and nov["current"]["gross_order_intake_aed"] == "11620.00"
    assert {s["status"] for s in nov["by_status"]} == {"In Production", "Pending Inventory",
                                                      "Ready to Dispatch"}


@pytest.mark.parametrize("instant,month", [
    ("2026-11-30T19:59:59+00:00", "2026-11"),  # 23:59:59 Dubai
    ("2026-11-30T20:00:00+00:00", "2026-12"),  # 00:00 Dubai on 1 December
])
def test_current_month_uses_business_timezone(client: TestClient, pin_clock, instant: str,
                                              month: str) -> None:
    pin_clock(instant)
    login(client, "meera@polypack.example")
    assert client.get("/api/reports/monthly-sales").json()["current"]["month"] == month


@pytest.mark.parametrize("bad", ["2026-13", "11-2026", "2026-1", "x"])
def test_invalid_month_rejected(client: TestClient, bad: str) -> None:
    login(client, "meera@polypack.example")
    r = client.get(f"/api/reports/monthly-sales?month={bad}")
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"


def _so(s, so_id: str, day: str, total: str, status: str = "In Production",  # type: ignore[no-untyped-def]
        customer: str = "CUST001") -> None:
    s.execute(text("INSERT INTO sales_orders (so_id, order_date, customer_id, sku, quantity, unit, "
                   "unit_price_aed, total_value_aed, status, record_source) VALUES (:i, :d, :c, "
                   "'SKU001', 1, 'PCS', :t, :t, :st, 'application')"),
              {"i": so_id, "d": day, "c": customer, "t": total, "st": status})
    s.flush()


def test_month_boundaries_decimals_and_exceptional_orders(owner_session) -> None:
    s, ctx = owner_session, make_ctx("EMP006", "EMPLOYEE", "SALES")
    _so(s, "SO-T-1", "2027-01-01", "0.10")           # first day of month
    _so(s, "SO-T-2", "2027-01-31", "0.20")           # last day of month
    _so(s, "SO-T-3", "2027-02-01", "100.00")         # next month: excluded
    _so(s, "SO-T-4", "2026-12-31", "100.00")         # previous month: excluded from current
    _so(s, "SO-T-5", "2027-01-15", "50.05", status="Cancelled")
    _so(s, "SO-T-6", "2027-01-16", "7.01", customer="CUST005")  # customer On Hold
    rep = sales.monthly_sales(s, ctx, as_of=date(2027, 1, 20), timezone="Asia/Dubai")
    c = rep.current
    assert (c.month, c.period_start, c.period_end_exclusive) == ("2027-01", date(2027, 1, 1),
                                                                  date(2027, 2, 1))
    assert c.gross_order_intake_aed == D("7.31") and c.order_count == 3   # exact decimal sum
    assert c.on_hold_value_aed == D("7.01") and c.order_intake_excluding_on_hold_aed == D("0.30")
    assert (c.cancelled_order_count, c.cancelled_value_aed) == (1, D("50.05"))
    assert rep.previous.month == "2026-12" and rep.previous.gross_order_intake_aed == D("1475.00")


# ---- receivables (TS06) --------------------------------------------------------------

def _independent_receivables(engine, as_of: date):  # type: ignore[no-untyped-def]
    rows = q(engine, "SELECT customer_id, amount_aed - amount_paid_aed, due_date FROM customer_invoices "
                     "WHERE status <> 'Void' AND amount_aed > amount_paid_aed")
    total = sum((r[1] for r in rows), D("0"))
    overdue = sum((r[1] for r in rows if r[2] < as_of), D("0"))
    return total, overdue, {r[0] for r in rows}


def test_ts06_finance_receives_correct_data(client: TestClient, pin_clock, owner_engine) -> None:
    pin_clock("2026-12-05T09:00:00+04:00")
    assert login(client, "laila@polypack.example").status_code == 200
    rep = client.get("/api/finance/receivables").json()
    total, overdue, customers = _independent_receivables(owner_engine, date(2026, 12, 5))
    assert D(rep["totals"]["outstanding_aed"]) == total == D("15390.00")
    assert D(rep["totals"]["overdue_aed"]) == overdue == D("10350.00")
    assert rep["totals"]["not_yet_due_aed"] == "5040.00"
    assert {c["customer"]["id"] for c in rep["customers"]} == customers == {
        "CUST001", "CUST002", "CUST004", "CUST005"}
    assert "INV-SYN-0001" not in {i["invoice_id"] for i in rep["invoices"]}  # fully paid
    partial = next(i for i in rep["invoices"] if i["invoice_id"] == "INV-SYN-0003")
    assert (partial["outstanding_aed"], partial["days_overdue"], partial["aging_bucket"]) == (
        "3120.00", 20, "1-30 days")
    assert next(i for i in rep["invoices"] if i["invoice_id"] == "INV-SYN-0005")["aging_bucket"] == \
        "61-90 days"
    prov = rep["provenance"]
    assert prov["synthetic"] is True and prov["record_sources"] == ["synthetic_supplement"]
    assert "Supplemental demonstration data" in prov["disclosure"]
    assert all(i["synthetic"] for i in rep["invoices"])
    assert sum(D(a["outstanding_aed"]) for a in rep["aging"]) == total
    cust = client.get("/api/customers/CUST005").json()["receivables"]
    assert (cust["outstanding_aed"], cust["overdue_aed"]) == ("4950.00", "4950.00")


@pytest.mark.parametrize("username", ["ravi@polypack.example", "imran@polypack.example",
                                      "karan@polypack.example"])
def test_ts06_denied_for_non_finance_roles(client: TestClient, username: str) -> None:
    login(client, username)
    for path in ("/api/finance/receivables", "/api/finance/invoices",
                 "/api/finance/invoices/INV-SYN-0002",
                 "/api/finance/invoices?customer_id=CUST005&outstanding_only=true"):
        r = client.get(path)
        assert r.status_code == 403, (username, path)
        assert "INV-SYN" not in r.text and "15390" not in r.text


def test_receivables_service_denies_non_finance_contexts(owner_session) -> None:
    from app.core.errors import PermissionDenied

    for ctx in (make_ctx("EMP001", "EMPLOYEE", "PRODUCTION"), make_ctx("EMP005", "ADMIN", "IT")):
        with pytest.raises(PermissionDenied):
            finance.receivables_report(owner_session, ctx, as_of=date(2026, 12, 5))


def test_void_invoices_are_not_outstanding(owner_session) -> None:
    s = owner_session
    s.execute(text("UPDATE customer_invoices SET status = 'Void' WHERE invoice_id = 'INV-SYN-0005'"))
    s.flush()
    rep = finance.receivables_report(s, FIN, as_of=date(2026, 12, 5))
    assert rep.totals.outstanding_aed == D("12090.00")  # 15390 - 3300


# ---- derived tasks --------------------------------------------------------------------

def _tasks(s, ctx, as_of: date) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return {t.task_id: t.task_type for t in
            reports.derive_tasks(s, ctx, as_of=as_of, timezone="Asia/Dubai").tasks}


def test_tasks_are_derived_and_role_scoped(owner_session) -> None:
    s, d = owner_session, date(2026, 12, 5)
    manager = _tasks(s, make_ctx("EMP003", "MANAGER", "PROCUREMENT"), d)
    assert {"approval:PR-2026-001:1", "approval:PR-2026-002:1", "replenish:RM002", "replenish:RM004",
            "replenish:RM006", "confirm-inbound:RM001", "hold-review:SO-2026-204",
            "order-follow-up:SO-2026-202"} <= set(manager)
    assert not any(t.startswith("collect:") for t in manager)
    finance_ = _tasks(s, FIN, d)
    assert set(finance_) == {"approval:PR-2026-004:2", "hold-review:SO-2026-204",
                             "collect:CUST002", "collect:CUST004", "collect:CUST005"}
    employee = _tasks(s, make_ctx("EMP001", "EMPLOYEE", "PRODUCTION"), d)
    assert employee == {}  # nothing in the records needs EMP001 today
    assert _tasks(s, make_ctx("EMP001", "EMPLOYEE", "PRODUCTION"), date(2026, 12, 9)) == {
        "production:MO-2026-302": "PRODUCTION_FOLLOW_UP"}
    requester = _tasks(s, make_ctx("EMP002", "EMPLOYEE", "PROCUREMENT"), d)
    assert {"my-request:PR-2026-001", "my-request:PR-2026-002", "my-request:PR-2026-004",
            "replenish:RM006"} <= set(requester)
    assert not any(t.startswith(("approval:", "hold-review:")) for t in requester)
    sales_emp = _tasks(s, make_ctx("EMP006", "EMPLOYEE", "SALES"), d)
    assert set(sales_emp) == {"order-follow-up:SO-2026-202", "order-follow-up:SO-2026-204"}
    assert _tasks(s, make_ctx("EMP005", "ADMIN", "IT"), d) == {}


def test_tasks_follow_records_and_reference_real_entities(owner_session) -> None:
    s, d = owner_session, date(2026, 12, 5)
    mgr = make_ctx("EMP003", "MANAGER", "PROCUREMENT")
    for t in reports.derive_tasks(s, mgr, as_of=d, timezone="Asia/Dubai").tasks:
        table, key = {"purchase_request": ("purchase_requests", "pr_id"),
                      "raw_material": ("raw_materials", "material_id"),
                      "sales_order": ("sales_orders", "so_id"),
                      "purchase_order": ("purchase_orders", "po_id")}[t.entity_type]
        assert s.execute(text(f"SELECT 1 FROM {table} WHERE {key} = :i"), {"i": t.entity_id}).scalar()
    s.execute(text("UPDATE approval_steps SET status = 'Approved', decided_at = now() "
                   "WHERE pr_id = 'PR-2026-001'"))
    s.execute(text("UPDATE inventory_balances SET on_hand_qty = 5000 WHERE inventory_id = 'INV002'"))
    s.execute(text("UPDATE purchase_requests SET status = 'Approval Blocked', status_reason = "
                   "'test' WHERE pr_id = 'PR-2026-002'"))
    s.flush()
    after = _tasks(s, mgr, d)
    assert "approval:PR-2026-001:1" not in after and "replenish:RM002" not in after
    assert _tasks(s, make_ctx("EMP005", "ADMIN", "IT"), d) == {
        "blocked-approval:PR-2026-002": "RESOLVE_BLOCKED_APPROVAL"}


def test_overview_counts(client: TestClient, pin_clock) -> None:
    pin_clock("2026-12-05T09:00:00+04:00")
    login(client, "laila@polypack.example")
    ov = client.get("/api/reports/overview").json()
    assert ov["inventory"]["raw_materials"]["uncovered"] == ["RM002", "RM004", "RM006"]
    assert ov["inventory"]["products_without_inventory_record"] == ["SKU005"]
    assert ov["purchasing"] == {"pending_purchase_orders": 2, "overdue_purchase_orders": 0,
                                "unknown_outstanding_purchase_orders": 1}
    assert ov["sales"]["requiring_attention"] == 2 and ov["sales"]["blocked"] == 1
    assert ov["receivables"]["outstanding_aed"] == "15390.00" and ov["receivables"]["synthetic"]
    assert ov["requests"]["pending_approvals_assigned_to_me"] == 1
    assert ov["omitted_sections"] == [] and ov["open_tasks"] == 5


# ---- infrastructure -------------------------------------------------------------------

def test_production_mode_disables_docs_and_hides_readiness_details(seeded, app_engine,
                                                                   monkeypatch) -> None:
    from fastapi.testclient import TestClient as TC
    from sqlalchemy.orm import sessionmaker

    from app.core.config import get_settings
    from app.core.db import get_db
    from app.main import create_app

    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    try:
        factory = sessionmaker(bind=app_engine)

        def _db():  # type: ignore[no-untyped-def]
            with factory() as s:
                yield s

        app = create_app()
        app.dependency_overrides[get_db] = _db
        with TC(app) as c:
            assert c.get("/api/docs").status_code == 404
            assert c.get("/api/openapi.json").status_code == 404
            ready = c.get("/api/health/ready")
            assert ready.status_code == 200 and ready.json() == {"status": "ready"}
            assert "ollama" not in ready.text and "schema_revision" not in ready.text
    finally:
        monkeypatch.delenv("APP_ENV")
        monkeypatch.setenv("APP_ENV", "test")
        get_settings.cache_clear()
    from app.main import create_app as again

    with TC(again()) as dev:  # back in test mode: docs available again
        assert dev.get("/api/openapi.json").status_code == 200
