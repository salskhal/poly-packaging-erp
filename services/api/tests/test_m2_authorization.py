"""M2 authorisation: role x endpoint matrix, resource scoping, field-level
filtering and sensitive-field exclusion. All checks go through the HTTP API."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from tests.conftest import TEST_PW, TEST_USER, login, q

pytestmark = pytest.mark.usefixtures("clean_seed")

EMPLOYEE, MANAGER, FINANCE, ADMIN = ("ravi@polypack.example", "karan@polypack.example",
                                     "laila@polypack.example", "imran@polypack.example")
ROLES = {"EMPLOYEE": EMPLOYEE, "MANAGER": MANAGER, "FINANCE": FINANCE, "ADMIN": ADMIN}
ALL = {"EMPLOYEE", "MANAGER", "FINANCE", "ADMIN"}

# endpoint -> roles that get 200 (everyone else must get 403)
MATRIX: dict[str, set[str]] = {
    "/api/customers": ALL,
    "/api/customers/CUST005": ALL,
    "/api/vendors": ALL,
    "/api/vendors/VEND005": ALL,
    "/api/products": ALL,
    "/api/products/SKU002": ALL,
    "/api/raw-materials": ALL,
    "/api/raw-materials/RM001": ALL,
    "/api/employees": ALL,
    "/api/employees/EMP003": ALL,
    "/api/inventory": ALL,
    "/api/inventory/summary": ALL,
    "/api/inventory/INV001": ALL,
    "/api/purchase-requests": ALL,
    "/api/purchase-orders": ALL,
    "/api/purchase-orders/PO-2026-101": ALL,
    "/api/sales-orders": ALL,
    "/api/sales-orders/SO-2026-204": ALL,
    "/api/production-orders": ALL,
    "/api/production-orders/MO-2026-302": ALL,
    "/api/reports/overview": ALL,
    "/api/reports/tasks": ALL,
    "/api/reports/low-stock": ALL,
    "/api/reports/pending-purchase-orders": ALL,
    "/api/reports/orders-requiring-attention": ALL,
    "/api/reports/production-status": ALL,
    "/api/approvals/assigned": {"MANAGER", "FINANCE"},
    "/api/reports/monthly-sales": {"EMPLOYEE", "MANAGER", "FINANCE"},
    "/api/finance/receivables": {"FINANCE"},
    "/api/finance/invoices": {"FINANCE"},
    "/api/finance/invoices/INV-SYN-0005": {"FINANCE"},
}
CASES = [(path, role) for path in MATRIX for role in sorted(ALL)]


@pytest.mark.parametrize("path,role", CASES, ids=[f"{r}:{p}" for p, r in CASES])
def test_role_endpoint_matrix(client: TestClient, path: str, role: str) -> None:
    assert login(client, ROLES[role]).status_code == 200
    r = client.get(path)
    expected = 200 if role in MATRIX[path] else 403
    assert r.status_code == expected, (role, path, r.status_code, r.text[:200])
    if expected == 403:
        body = r.json()
        assert body["error"]["code"] == "FORBIDDEN" and body["error"]["correlation_id"]
        assert set(body) == {"error"}  # nothing else leaks with the denial


@pytest.mark.parametrize("path", list(MATRIX))
def test_unauthenticated_requests_are_rejected(client: TestClient, path: str) -> None:
    r = client.get(path)
    assert r.status_code == 401 and r.json()["error"]["code"] == "NOT_AUTHENTICATED"


def test_denials_are_audited(client: TestClient, owner_engine) -> None:
    login(client, EMPLOYEE)
    before = q(owner_engine, "SELECT count(*) FROM audit_events WHERE action='authz.permission_denied' "
                             "AND actor_employee_id='EMP001'")[0][0]
    assert client.get("/api/finance/receivables").status_code == 403
    rows = q(owner_engine, "SELECT details FROM audit_events WHERE action='authz.permission_denied' "
                           "AND actor_employee_id='EMP001' ORDER BY occurred_at DESC LIMIT 1")
    after = q(owner_engine, "SELECT count(*) FROM audit_events WHERE action='authz.permission_denied' "
                            "AND actor_employee_id='EMP001'")[0][0]
    assert after == before + 1
    assert rows[0][0] == {"permission": "finance:read", "resource": "finance.receivables"}


def test_inactive_employee_loses_access_immediately(client: TestClient, fixture_user, owner_engine) -> None:
    assert login(client, TEST_USER, TEST_PW).status_code == 200
    assert client.get("/api/sales-orders").status_code == 200
    q(owner_engine, "UPDATE employees SET status='Inactive' WHERE employee_id=:e", e=fixture_user)
    assert client.get("/api/sales-orders").status_code == 401
    assert client.get("/api/reports/overview").status_code == 401


def test_deactivated_account_loses_access_immediately(client: TestClient, fixture_user, owner_engine) -> None:
    assert login(client, TEST_USER, TEST_PW).status_code == 200
    q(owner_engine, "UPDATE user_accounts SET is_active=false WHERE employee_id=:e", e=fixture_user)
    assert client.get("/api/inventory").status_code == 401


# ---- purchase-request resource scoping -------------------------------------------------

def _pr_ids(client: TestClient) -> set[str]:
    r = client.get("/api/purchase-requests")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == len(body["items"])
    return {i["pr_id"] for i in body["items"]}


ALL_PRS = {"PR-2026-001", "PR-2026-002", "PR-2026-003", "PR-2026-004"}


@pytest.mark.parametrize("username,expected", [
    ("ravi@polypack.example", {"PR-2026-003"}),                       # EMP001: own only
    ("nadia@polypack.example", {"PR-2026-001", "PR-2026-002", "PR-2026-004"}),  # EMP002: own
    ("meera@polypack.example", set()),                                # EMP006: none raised
    ("karan@polypack.example", ALL_PRS),                              # assigned approver
    ("laila@polypack.example", ALL_PRS),                              # pr:read_all
    ("imran@polypack.example", ALL_PRS),                              # pr:read_all, no values
])
def test_purchase_request_list_scope(client: TestClient, username: str, expected: set[str]) -> None:
    login(client, username)
    assert _pr_ids(client) == expected


def test_cross_user_purchase_request_detail_is_not_found_and_audited(client: TestClient,
                                                                    owner_engine) -> None:
    login(client, EMPLOYEE)  # EMP001 raised only PR-2026-003
    own = client.get("/api/purchase-requests/PR-2026-003")
    assert own.status_code == 200 and own.json()["access_basis"] == ["owner"]
    other = client.get("/api/purchase-requests/PR-2026-001")
    missing = client.get("/api/purchase-requests/PR-2099-999")
    assert other.status_code == missing.status_code == 404
    assert other.json()["error"]["code"] == missing.json()["error"]["code"] == "NOT_FOUND"
    # identical shape: an out-of-scope id is indistinguishable from a missing one
    assert other.json()["error"]["message"].replace("PR-2026-001", "X") == \
        missing.json()["error"]["message"].replace("PR-2099-999", "X")
    rows = q(owner_engine, "SELECT entity_id FROM audit_events WHERE action='authz.resource_out_of_scope' "
                           "AND actor_employee_id='EMP001'")
    assert ("PR-2026-001",) in [tuple(r) for r in rows]


def test_approver_sees_steps_and_basis(client: TestClient) -> None:
    login(client, FINANCE)
    d = client.get("/api/purchase-requests/PR-2026-004").json()
    assert "assigned_approver" in d["access_basis"] and "read_all" in d["access_basis"]
    assert [(s["sequence"], s["approval_level"], s["status"]) for s in d["approval_steps"]] == [
        (1, "DEPT_MANAGER", "Approved"), (2, "FINANCE_MANAGER", "Pending")]
    assert d["current_approver"]["id"] == "EMP004" and d["total_value_aed"] == "37500.00"


@pytest.fixture
def scoped_records(clean_seed, owner_engine):  # type: ignore[no-untyped-def]
    """An isolated test-only MANAGER with no approver configuration, and one PR raised
    by EMP006 (Sales) with no approval steps. Removed afterwards."""
    from app.core.security import hash_password

    q(owner_engine, "INSERT INTO employees (employee_id, full_name, department_code, app_role, email, "
                    "status, record_source) VALUES ('TST-MGR', 'Test Manager', 'IT', 'MANAGER', "
                    "'tst.mgr@test.example', 'Active', 'application')")
    q(owner_engine, "INSERT INTO user_accounts (employee_id, username, password_hash, record_source) "
                    "VALUES ('TST-MGR', 'tst.mgr@test.example', :h, 'application')",
      h=hash_password(TEST_PW))
    q(owner_engine, "INSERT INTO purchase_requests (pr_id, request_date, submitted_at, requester_id, "
                    "vendor_id, material_id, quantity, unit, unit_cost_aed, total_value_aed, status, "
                    "source_channel, record_source) VALUES ('PR-TST-901', '2026-12-05', now(), "
                    "'EMP006', 'VEND002', 'RM003', 7, 'KG', 22.5, 157.5, "
                    "'Pending Manager Approval', 'web', 'application')")
    yield
    q(owner_engine, "DELETE FROM purchase_requests WHERE pr_id='PR-TST-901'")
    q(owner_engine, "DELETE FROM user_sessions WHERE user_id IN (SELECT user_id FROM user_accounts "
                    "WHERE employee_id='TST-MGR')")
    q(owner_engine, "DELETE FROM audit_events WHERE actor_employee_id='TST-MGR'")
    q(owner_engine, "DELETE FROM user_accounts WHERE employee_id='TST-MGR'")
    q(owner_engine, "DELETE FROM employees WHERE employee_id='TST-MGR'")


def test_manager_scope_follows_department_approver_fallback(client: TestClient, scoped_records) -> None:
    # EMP003 is the configured (fallback) department approver for SALES: sees the request
    # although no approval step is assigned to him yet.
    login(client, MANAGER)
    d = client.get("/api/purchase-requests/PR-TST-901")
    assert d.status_code == 200 and d.json()["access_basis"] == ["department_approver"]
    # A manager without that configuration does not, even with the same role.
    login(client, "tst.mgr@test.example", TEST_PW)
    assert client.get("/api/purchase-requests/PR-TST-901").status_code == 404
    assert "PR-TST-901" not in _pr_ids(client)
    # ...and the request owner's colleague in Sales (EMPLOYEE) does not either.
    login(client, "meera@polypack.example")  # EMP006 is the requester here
    assert client.get("/api/purchase-requests/PR-TST-901").json()["access_basis"] == ["owner"]
    login(client, EMPLOYEE)
    assert client.get("/api/purchase-requests/PR-TST-901").status_code == 404


def test_assigned_approvals_are_user_specific(client: TestClient) -> None:
    login(client, MANAGER)
    mine = {(a["pr_id"], a["sequence"]) for a in client.get("/api/approvals/assigned").json()}
    assert mine == {("PR-2026-001", 1), ("PR-2026-002", 1)}
    login(client, FINANCE)
    got = client.get("/api/approvals/assigned").json()
    assert {(a["pr_id"], a["sequence"]) for a in got} == {("PR-2026-004", 2)}
    assert got[0]["imported"] is True and "D6" in got[0]["eligibility_note"]


# ---- field-level filtering -------------------------------------------------------------

SECRET_KEYS = {"password_hash", "token_hash", "csrf_token_hash", "session_id", "user_id",
               "failed_login_count", "locked_until", "last_failed_login_at", "last_login_at",
               "password_changed_at", "username"}


def _keys(obj) -> set[str]:  # type: ignore[no-untyped-def]
    if isinstance(obj, dict):
        return set(obj) | {k for v in obj.values() for k in _keys(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in _keys(v)}
    return set()


@pytest.mark.parametrize("role", sorted(ALL))
def test_employee_responses_never_expose_authentication_data(client: TestClient, role: str) -> None:
    login(client, ROLES[role])
    for path in ("/api/employees", "/api/employees/EMP005"):
        r = client.get(path)
        assert r.status_code == 200
        assert not (_keys(r.json()) & SECRET_KEYS), path
        assert "$argon2" not in r.text
    items = client.get("/api/employees").json()["items"]
    if role == "ADMIN":  # admin:users sees only whether an account exists and is active
        assert all(set(i["account"]) == {"has_account", "account_active"} for i in items)
    else:
        assert all(i["account"] is None for i in items)


def test_admin_sees_operational_records_without_commercial_values(client: TestClient) -> None:
    login(client, ADMIN)
    po = client.get("/api/purchase-orders").json()
    assert po["restricted_fields"] == ["unit_cost_aed", "total_value_aed"]
    assert all(i["total_value_aed"] is None and i["unit_cost_aed"] is None for i in po["items"])
    so = client.get("/api/sales-orders/SO-2026-202").json()
    assert so["total_value_aed"] is None and so["unit_price_aed"] is None
    assert "total_value_aed" in so["restricted_fields"]
    pr = client.get("/api/purchase-requests/PR-2026-004").json()
    assert pr["total_value_aed"] is None and pr["unit_cost_aed"] is None
    mat = client.get("/api/raw-materials/RM001").json()
    assert mat["unit_cost_aed"] is None
    assert all(line["total_value_aed"] is None for line in mat["purchase_orders"])
    cust = client.get("/api/customers/CUST001").json()
    assert cust["payment_terms"] is None and cust["receivables"] is None
    assert all(line["total_value_aed"] is None for line in cust["sales_orders"])
    vend = client.get("/api/vendors/VEND001").json()
    assert all(line["total_value_aed"] is None for line in vend["purchase_orders"])
    # no AED figure from orders, POs or PRs appears anywhere in these responses
    for text in (json.dumps(po), json.dumps(so), json.dumps(pr), json.dumps(cust), json.dumps(vend)):
        for value in ("39000", "5440", "37500", "5040", "23400"):
            assert value not in text


def test_business_roles_see_commercial_values(client: TestClient) -> None:
    login(client, EMPLOYEE)
    so = client.get("/api/sales-orders/SO-2026-202").json()
    assert so["total_value_aed"] == "5440.00" and so["unit_price_aed"] == "0.6800"
    assert so["restricted_fields"] == []


@pytest.mark.parametrize("role", ["EMPLOYEE", "MANAGER", "ADMIN"])
def test_receivables_cannot_be_reached_through_related_endpoints(client: TestClient, role: str) -> None:
    login(client, ROLES[role])
    cust = client.get("/api/customers/CUST005").json()
    assert cust["receivables"] is None and "receivables" in cust["restricted_fields"]
    ov = client.get("/api/reports/overview").json()
    assert ov["receivables"] is None and "receivables" in ov["omitted_sections"]
    tasks = client.get("/api/reports/tasks").json()["tasks"]
    assert not [t for t in tasks if t["task_type"] == "COLLECT_OVERDUE_RECEIVABLE"]
    for text in (json.dumps(cust), json.dumps(ov), json.dumps(tasks)):
        assert "INV-SYN" not in text and "invoice" not in text.lower()


def test_admin_overview_omits_value_sections(client: TestClient) -> None:
    login(client, ADMIN)
    ov = client.get("/api/reports/overview").json()
    assert ov["sales_this_month"] is None and ov["receivables"] is None
    assert {"sales_this_month", "receivables"} <= set(ov["omitted_sections"])
    assert ov["requests"]["pending_approvals_assigned_to_me"] is None


def test_business_api_responses_are_not_cacheable(client: TestClient) -> None:
    login(client, FINANCE)
    for path in ("/api/finance/receivables", "/api/reports/overview", "/api/purchase-requests"):
        r = client.get(path)
        assert r.headers["Cache-Control"] == "no-store" and "Cookie" in r.headers["Vary"]
    login(client, EMPLOYEE)
    denied = client.get("/api/finance/receivables")
    assert denied.status_code == 403 and denied.headers["Cache-Control"] == "no-store"
