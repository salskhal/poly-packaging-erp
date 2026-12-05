"""Regressions for the findings of the independent M3 validation."""

from __future__ import annotations

import pytest

from tests.m3 import add_employee

SECRET = "Budget AED 37,500 at 18.75 per KG"


def _code(r) -> str:  # type: ignore[no-untyped-def]
    return r.json()["error"]["code"]


def _large(world) -> str:  # type: ignore[no-untyped-def]
    return world.ravi.request("RM005", "VEND003", "2000", notes=SECRET).json()["pr_id"]


def test_user_text_with_amounts_is_withheld_from_admin(world) -> None:
    pr = _large(world)
    world.karan.decide(pr, comment=SECRET)
    po = world.laila.decide(pr, comment=SECRET).json()["purchase_order_id"]
    world.nadia.post(f"/api/purchase-orders/{po}/receipts",
                     {"quantity": "5", "unit": "KG", "inventory_id": "INV005", "notes": SECRET})
    for path in (f"/api/purchase-requests/{pr}", "/api/purchase-requests",
                 f"/api/purchase-orders/{po}", "/api/inventory/INV005", "/api/reports/tasks"):
        r = world.imran.get(path)
        assert r.status_code == 200 and "37,500" not in r.text and "18.75" not in r.text, path
    detail = world.imran.get(f"/api/purchase-requests/{pr}").json()
    assert {"notes", "approval_steps.comment"} <= set(detail["restricted_fields"])
    assert SECRET in world.laila.get(f"/api/purchase-requests/{pr}").text


def test_cancellation_reason_is_withheld_from_admin(world) -> None:
    pr = _large(world)
    world.ravi.post(f"/api/purchase-requests/{pr}/cancel", {"reason": SECRET, "expected_version": 1})
    for path in (f"/api/purchase-requests/{pr}", "/api/purchase-requests"):
        assert "37,500" not in world.imran.get(path).text, path
    assert "37,500" in world.ravi.get(f"/api/purchase-requests/{pr}").json()["status_reason"]


def test_ineligible_pending_approver_is_visible_not_silent(world) -> None:
    pr = world.ravi.request().json()["pr_id"]
    world.sql("UPDATE user_accounts SET is_active=false WHERE employee_id='EMP003'")
    blockers = world.ravi.get(f"/api/purchase-requests/{pr}").json()["actions"]["approval_blockers"]
    assert [b["code"] for b in blockers] == ["APPROVER_NOT_ELIGIBLE"]
    tasks = world.imran.get("/api/reports/tasks").json()["tasks"]
    assert any(t["entity_id"] == pr and t["task_type"] == "RESOLVE_BLOCKED_APPROVAL" for t in tasks)


@pytest.mark.parametrize("quantity", ["1E+1000000", "1E+999999999", "1E-1000000", "9" * 40])
def test_absurd_numbers_are_validation_errors(world, quantity) -> None:
    assert world.ravi.request(quantity=quantity).status_code == 422
    r = world.nadia.post("/api/purchase-orders/PO-2026-102/receipts",
                         {"quantity": quantity, "unit": "KG", "inventory_id": "INV003"})
    assert r.status_code == 422


@pytest.mark.parametrize("path", [
    "/api/purchase-requests/{}/cancel", "/api/purchase-orders/{}/receipts",
    "/api/sales-orders/{}/hold-review", "/api/sales-orders/{}/release"])
def test_oversized_record_ids_are_rejected(world, path) -> None:
    assert world.karan.post(path.format("X" * 250), {}).status_code == 422


def test_imported_pending_step_with_a_source_decision_cannot_advance(world) -> None:
    step = "pr_id='PR-2026-004' AND status='Pending'"
    world.sql(f"UPDATE approval_steps SET source_decision='Rejected' WHERE {step}")
    approver = world.one(f"SELECT approver_id FROM approval_steps WHERE {step}")
    actor = {"EMP003": world.karan, "EMP004": world.laila}[approver]
    r = actor.decide("PR-2026-004")
    assert _code(r) == "IMPORTED_HISTORY_INVALID"
    assert world.count("purchase_orders", "purchase_request_id='PR-2026-004'") == 0


def test_future_dated_imported_decision_cannot_advance(world) -> None:
    world.sql("UPDATE approval_steps SET source_decision_date='2031-01-01', decided_at=NULL "
              "WHERE pr_id='PR-2026-004' AND status='Approved'")
    assert _code(world.laila.decide("PR-2026-004")) == "IMPORTED_HISTORY_INVALID"


def test_stage_added_mid_flight_keeps_level_order(world) -> None:
    add_employee(world.owner, "TST-SEN", "SENIOR_APPROVER", "FINANCE")
    world.sql("UPDATE approval_policies SET is_active=false WHERE approval_level='FINANCE_MANAGER'")
    pr = world.ravi.request("RM005", "VEND003", "6000").json()["pr_id"]
    world.sql("UPDATE approval_policies SET is_active=true WHERE approval_level='FINANCE_MANAGER'")
    assert world.karan.decide(pr).json()["pr_status"] == "Pending Finance Approval"
    assert world.laila.decide(pr).json()["pr_status"] == "Pending Senior Approval"
    senior = world.actor("tst-sen@test.example", "Fixture-Only-Passw0rd!")
    assert senior.decide(pr).json()["purchase_order_id"]
    levels = [r[0] for r in world.sql(
        "SELECT approval_level FROM approval_steps WHERE pr_id=:p ORDER BY sequence", p=pr)]
    assert levels == ["DEPT_MANAGER", "FINANCE_MANAGER", "SENIOR_APPROVER"]
