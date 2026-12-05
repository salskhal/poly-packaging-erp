"""Purchase request creation: BR01-BR04, BR06 (TS03, TS04), preview, cancel, D8."""

from __future__ import annotations

from decimal import Decimal

import pytest

from tests.m3 import add_employee


def _code(r) -> str:  # type: ignore[no-untyped-def]
    return r.json()["error"]["code"]


def _levels(body: dict) -> list[str]:
    return [s["approval_level"] for s in body["approval_stages"]]


def test_create_computes_value_and_snapshots_server_side(world) -> None:
    r = world.ravi.request(quantity="1000", priority="High", notes="Line 2 restock")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pr_id"] == "PR-2026-005"
    assert (body["total_value_aed"], body["unit_cost_aed"]) == ("9400.00", "9.4000")
    assert body["status"] == "Pending Manager Approval"
    assert _levels(body) == ["DEPT_MANAGER"]
    assert body["approval_stages"][0]["approver"]["id"] == "EMP003"  # Production -> fallback
    row = world.sql("SELECT requester_id, source_channel, record_source, created_by_actor_type, "
                    "submitted_at IS NOT NULL FROM purchase_requests WHERE pr_id='PR-2026-005'")[0]
    assert tuple(row) == ("EMP001", "web", "application", "human", True)
    assert world.count("purchase_orders", "purchase_request_id IS NOT NULL") == 0
    assert world.stock("INV002") == Decimal("850")  # a request never changes stock
    assert world.count("notifications", "recipient_employee_id='EMP003'") == 1
    assert world.count("outbound_messages", "status='SIMULATED_SENT' AND payload->>'simulated'='true'") == 2
    actions = {a for (a,) in world.sql("SELECT action FROM audit_events WHERE entity_id='PR-2026-005'")}
    assert {"purchase_request.created", "approval.assigned"} <= actions


@pytest.mark.parametrize("extra", ["requester_id", "total_value_aed", "unit_cost_aed", "approver_id",
                                   "actor_type", "role", "status", "source_channel"])
def test_client_cannot_supply_authoritative_fields(world, extra) -> None:
    r = world.ravi.post("/api/purchase-requests", {
        "material_id": "RM002", "vendor_id": "VEND001", "quantity": "10", "unit": "KG", extra: "1"})
    assert r.status_code == 422
    assert world.count("purchase_requests") == 4


@pytest.mark.parametrize(("body", "code", "status"), [
    ({"quantity": "0"}, "INVALID_QUANTITY", 422),
    ({"quantity": "-5"}, "INVALID_QUANTITY", 422),
    ({"quantity": "1.0001"}, "INVALID_QUANTITY", 422),
    ({"quantity": "1e30"}, "INVALID_QUANTITY", 422),
    ({"unit": "ROLL"}, "UNIT_MISMATCH", 422),
    ({"material": "RM999"}, "MATERIAL_NOT_FOUND", 422),
    ({"vendor": "VEND999"}, "VENDOR_NOT_FOUND", 422),
    ({"material": "RM006", "vendor": "VEND005"}, "VENDOR_INACTIVE", 409),  # BR04
])
def test_validation_refusals_store_nothing_and_are_audited(world, body, code, status) -> None:
    r = world.ravi.request(**body)
    assert (r.status_code, _code(r)) == (status, code), r.text
    assert world.count("purchase_requests") == 4
    assert world.count("idempotency_records") == 0
    assert world.count("audit_events", "action='purchase_request.validation_failed'") == 1


def test_nan_and_nul_are_rejected(world) -> None:
    assert world.ravi.request(quantity="NaN").status_code == 422
    assert world.ravi.request(notes="a\u0000b").status_code == 422


def test_ts03_two_stage_routing_for_37500(world) -> None:
    body = world.ravi.request("RM005", "VEND003", "2000").json()
    assert body["total_value_aed"] == "37500.00"
    assert _levels(body) == ["DEPT_MANAGER", "FINANCE_MANAGER"]
    assert [s["approver"]["id"] for s in body["approval_stages"]] == ["EMP003", "EMP004"]
    assert [s["status"] for s in body["approval_stages"]] == ["Pending", "Waiting"]


@pytest.mark.parametrize(("amount", "levels"), [
    ("25000.00", ["DEPT_MANAGER"]),
    ("25000.01", ["DEPT_MANAGER", "FINANCE_MANAGER"]),
    ("37500.00", ["DEPT_MANAGER", "FINANCE_MANAGER"]),
    ("100000.00", ["DEPT_MANAGER", "FINANCE_MANAGER"]),
    ("100000.01", ["DEPT_MANAGER", "FINANCE_MANAGER", "SENIOR_APPROVER"]),
])
def test_br01_to_br03_exact_boundaries(world, amount, levels) -> None:
    world.sql("UPDATE raw_materials SET unit_cost_aed = 1 WHERE material_id='RM002'")
    body = world.ravi.request(quantity=amount).json()
    assert body["total_value_aed"] == amount and _levels(body) == levels


def test_thresholds_come_from_policy_records(world) -> None:
    world.sql("UPDATE approval_policies SET threshold_exclusive_aed = 5000 "
              "WHERE approval_level='FINANCE_MANAGER'")
    assert _levels(world.ravi.request(quantity="1000").json()) == ["DEPT_MANAGER", "FINANCE_MANAGER"]


def test_value_uses_half_up_rounding(world) -> None:
    world.sql("UPDATE raw_materials SET unit_cost_aed = 1.0050 WHERE material_id='RM002'")
    assert world.ravi.request(quantity="1").json()["total_value_aed"] == "1.01"


def test_missing_senior_approver_blocks_safely(world) -> None:
    body = world.ravi.request(quantity="20000").json()  # AED 188,000
    assert body["status"] == "Approval Blocked"
    assert "senior approver" in body["status_reason"].lower()
    assert [s["status"] for s in body["approval_stages"]] == ["Waiting", "Waiting", "Blocked"]
    assert world.count("approval_steps", f"pr_id='{body['pr_id']}' AND status='Pending'") == 0
    assert world.count("notifications", "recipient_employee_id='EMP005' AND "
                                        "notification_type='APPROVAL_BLOCKED'") == 1
    assert world.count("audit_events", "action='approval.blocked'") == 1
    assert world.karan.get("/api/approvals/assigned").json()[-1]["pr_id"] != body["pr_id"]


def test_missing_department_approver_blocks(world) -> None:
    world.sql("DELETE FROM department_approvers WHERE department_code='PRODUCTION'")
    body = world.ravi.request().json()
    assert body["status"] == "Approval Blocked"
    assert "No department approver is configured" in body["status_reason"]


@pytest.mark.parametrize("break_sql", [
    "UPDATE employees SET status='Inactive' WHERE employee_id='EMP003'",
    "UPDATE user_accounts SET is_active=false WHERE employee_id='EMP003'",
    "UPDATE employees SET app_role='EMPLOYEE' WHERE employee_id='EMP003'",
    "UPDATE department_approvers SET approver_employee_id='EMP005' WHERE department_code='PRODUCTION'",
])
def test_ineligible_configured_approver_is_never_assigned(world, break_sql) -> None:
    world.sql(break_sql)
    body = world.ravi.request().json()
    assert body["status"] == "Approval Blocked"
    assert body["approval_stages"][0]["approver"] is None


def test_manager_cannot_be_their_own_approver(world) -> None:
    body = world.karan.request().json()
    assert body["status"] == "Approval Blocked" and "cannot approve" in body["status_reason"]


def test_administrator_cannot_create(world) -> None:
    r = world.imran.request()
    assert r.status_code == 403
    assert world.count("audit_events", "action='authz.permission_denied' AND actor_employee_id='EMP005'") == 1


# ---- preview ----------------------------------------------------------------------------

def test_preview_computes_without_committing(world) -> None:
    before = (world.count("purchase_requests"), world.count("notifications"))
    r = world.ravi.post("/api/purchase-requests/preview", {
        "material_id": "RM005", "vendor_id": "VEND003", "quantity": "2000", "unit": "KG"})
    body = r.json()
    assert r.status_code == 200 and body["can_submit"] is True
    assert body["total_value_aed"] == "37500.00" and len(body["approval_stages"]) == 2
    assert body["availability"]["on_hand_quantity"] == "520.000"
    assert (world.count("purchase_requests"), world.count("notifications")) == before
    assert world.one("SELECT last_value FROM purchase_request_number_seq") == 4


def test_preview_reports_issues_and_submit_revalidates(world) -> None:
    data = {"material_id": "RM002", "vendor_id": "VEND001", "quantity": "1000", "unit": "KG"}
    assert world.ravi.post("/api/purchase-requests/preview", data).json()["can_submit"] is True
    world.sql("UPDATE vendors SET status='Inactive' WHERE vendor_id='VEND001'")
    assert _code(world.ravi.post("/api/purchase-requests", data)) == "VENDOR_INACTIVE"
    body = world.ravi.post("/api/purchase-requests/preview", data).json()
    assert body["can_submit"] is False and body["issues"][0]["code"] == "VENDOR_INACTIVE"


def test_resolve_material_and_vendor_never_guesses(world) -> None:
    assert [m["id"] for m in world.ravi.get("/api/resolve/material?q=printing ink").json()] == ["RM003", "RM004"]
    assert [m["id"] for m in world.ravi.get("/api/resolve/material?q=rm002").json()] == ["RM002"]
    assert world.ravi.get("/api/resolve/vendor?q=%25").json() == []


# ---- BR06 -------------------------------------------------------------------------------

def test_ts04_original_open_request_is_blocked(world) -> None:
    r = world.nadia.request("RM001", "VEND001", "3000")
    assert (r.status_code, _code(r)) == (409, "DUPLICATE_SUSPECTED")
    assert r.json()["error"]["details"]["duplicate"] == {"pr_id": "PR-2026-001", "basis": "open_request"}
    assert world.count("purchase_requests") == 4
    assert world.count("audit_events", "action='purchase_request.duplicate_prevented' "
                                       "AND entity_id='PR-2026-001'") == 1


def test_ts04_literal_rule_inside_24_hours(world) -> None:
    """Even without the open-request extension: a terminal original within 24 h blocks."""
    world.sql("UPDATE purchase_requests SET status='Rejected' WHERE pr_id='PR-2026-001'")
    world.pin("2026-12-01T15:00:00+04:00")
    r = world.nadia.request("RM001", "VEND001", "3000")
    assert r.json()["error"]["details"]["duplicate"]["basis"] == "within_24_hours"


@pytest.mark.parametrize(("when", "blocked"), [
    ("2026-12-02T23:59:00+04:00", True),   # window start is still on the request date
    ("2026-12-03T00:00:01+04:00", False),  # whole of 12-01 lies more than 24 h back
])
def test_imported_date_only_rows_are_treated_conservatively(world, when, blocked) -> None:
    world.sql("UPDATE purchase_requests SET status='Rejected' WHERE pr_id='PR-2026-001'")
    world.pin(when)
    assert world.nadia.request("RM001", "VEND001", "3000").status_code == (409 if blocked else 200)
    assert world.one("SELECT submitted_at FROM purchase_requests WHERE pr_id='PR-2026-001'") is None


def test_terminal_state_then_24h_boundary(world) -> None:
    first = world.ravi.request().json()["pr_id"]
    assert _code(world.ravi.request()) == "DUPLICATE_SUSPECTED"  # open
    assert world.karan.decide(first, "reject", "Not needed").status_code == 200
    world.pin("2026-12-06T10:00:00+04:00")  # exactly 24 h: still inside
    assert _code(world.ravi.request()) == "DUPLICATE_SUSPECTED"
    world.pin("2026-12-06T10:00:01+04:00")
    assert world.ravi.request().status_code == 200


def test_open_request_blocks_regardless_of_age(world) -> None:
    world.ravi.request()
    world.pin("2027-03-01T10:00:00+04:00")
    assert _code(world.ravi.request()) == "DUPLICATE_SUSPECTED"


def test_distinct_requests_are_allowed(world) -> None:
    assert world.ravi.request().status_code == 200
    assert world.ravi.request(quantity="1001").status_code == 200
    assert world.ravi.request(vendor="VEND002").status_code == 200
    assert world.meera.request().status_code == 200  # another requester
    assert _code(world.ravi.request(quantity="1000.000")) == "DUPLICATE_SUSPECTED"


# ---- cancellation (resolves the R19 'blocked forever' residual) ------------------------------

def test_requester_can_cancel_a_blocked_request(world) -> None:
    pr = world.ravi.request(quantity="20000").json()
    path = f"/api/purchase-requests/{pr['pr_id']}/cancel"
    body = {"reason": "Approver not configured", "expected_version": pr["version"]}
    assert world.laila.post(path, body).status_code == 403  # visible, not the owner
    assert world.meera.post(path, body).status_code == 404  # out of scope
    r = world.ravi.post(path, body)
    assert r.status_code == 200 and r.json()["status"] == "Cancelled"
    assert {s["status"] for s in r.json()["approval_stages"]} == {"Cancelled"}
    assert _code(world.ravi.post(path, body)) == "INVALID_STATE"


# ---- numbering (D8) ----------------------------------------------------------------------

def test_numbering_across_year_boundary(world) -> None:
    world.pin("2026-12-31T23:30:00+04:00")
    old = world.ravi.request(quantity="11").json()["pr_id"]
    world.pin("2027-01-01T00:30:00+04:00")  # still 2026 in UTC: the business year decides
    new = world.ravi.request(quantity="12").json()["pr_id"]
    assert (old, new) == ("PR-2026-005", "PR-2027-006")
    assert world.karan.decide(new).json()["purchase_order_id"] == "PO-2027-104"


def test_three_stage_fixture_requester_cannot_be_senior(world) -> None:
    add_employee(world.owner, "TST-SEN", "SENIOR_APPROVER", "FINANCE")
    senior = world.actor("tst-sen@test.example", "Fixture-Only-Passw0rd!")
    body = senior.request(quantity="20000").json()
    assert body["status"] == "Approval Blocked"
