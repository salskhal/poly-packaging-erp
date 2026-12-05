"""Sequential approvals, PO creation, imported in-flight requests (D6), TS07."""

from __future__ import annotations

import pytest

from app.schemas.workflow import DecisionInput
from app.services import approvals
from app.services.access import agent_context
from app.services.commands import BusinessError
from tests.m3 import TTL, add_employee, bt, ctx_for, new_key


def _code(r) -> str:  # type: ignore[no-untyped-def]
    return r.json()["error"]["code"]


def _pos(world, pr_id: str) -> int:  # type: ignore[no-untyped-def]
    return world.count("purchase_orders", f"purchase_request_id='{pr_id}'")


def _step(world, pr_id: str, seq: int = 1) -> int:  # type: ignore[no-untyped-def]
    return world.one("SELECT step_id FROM approval_steps WHERE pr_id=:p AND sequence=:s",
                     p=pr_id, s=seq)


def _decide(actor, step_id: int, version: int = 1, decision: str = "approve", comment=None):  # type: ignore[no-untyped-def]
    return actor.post(f"/api/approvals/{step_id}/decision",
                      {"decision": decision, "comment": comment, "expected_version": version})


def test_one_stage_approval_creates_po_atomically(world) -> None:
    pr = world.ravi.request().json()["pr_id"]
    r = world.karan.decide(pr, comment="OK")
    assert r.status_code == 200, r.text
    assert r.json()["pr_status"] == "Approved" and r.json()["purchase_order_id"] == "PO-2026-104"
    po = world.sql("SELECT purchase_request_id, vendor_id, material_id, quantity, total_value_aed, "
                   "unit_cost_aed, po_date, expected_delivery, quantity_received, "
                   "quantity_received_basis, status, record_source, created_by "
                   "FROM purchase_orders WHERE po_id='PO-2026-104'")[0]
    assert [str(v) for v in po] == [pr, "VEND001", "RM002", "1000.000", "9400.00", "9.4000",
                                    "2026-12-05", "2027-01-04", "0.000", "goods_receipts", "Open",
                                    "application", "EMP003"]
    assert world.stock("INV002") == 850  # a PO never changes stock
    assert world.count("notifications", "recipient_employee_id='EMP001' AND "
                                        "notification_type='REQUEST_APPROVED'") == 1
    actions = [a for (a,) in world.sql("SELECT action FROM audit_events")]
    for expected in ("approval.approved", "purchase_order.created", "purchase_request.approved"):
        assert expected in actions


def test_two_stage_is_strictly_sequential(world) -> None:
    pr = world.ravi.request("RM005", "VEND003", "2000").json()["pr_id"]
    early = _decide(world.laila, _step(world, pr, 2))
    assert (early.status_code, _code(early)) == (409, "INVALID_STATE")
    first = world.karan.decide(pr).json()
    assert first["pr_status"] == "Pending Finance Approval" and first["purchase_order_id"] is None
    assert first["next_approver"]["id"] == "EMP004" and _pos(world, pr) == 0
    assert world.count("notifications", "recipient_employee_id='EMP004'") == 1
    again = _decide(world.karan, _step(world, pr, 1), version=2)
    assert _code(again) == "INVALID_STATE"
    last = world.laila.decide(pr).json()
    assert last["pr_status"] == "Approved" and last["purchase_order_id"] and _pos(world, pr) == 1


def test_three_stage_with_isolated_senior_fixture(world) -> None:
    add_employee(world.owner, "TST-SEN", "SENIOR_APPROVER", "FINANCE")
    body = world.ravi.request(quantity="20000").json()
    assert body["status"] == "Pending Manager Approval"
    assert [s["approver"]["id"] for s in body["approval_stages"]] == ["EMP003", "EMP004", "TST-SEN"]
    pr = body["pr_id"]
    senior = world.actor("tst-sen@test.example", "Fixture-Only-Passw0rd!")
    assert _code(_decide(senior, _step(world, pr, 3))) == "INVALID_STATE"
    world.karan.decide(pr)
    assert world.laila.decide(pr).json()["pr_status"] == "Pending Senior Approval"
    assert _pos(world, pr) == 0
    assert senior.decide(pr).json()["pr_status"] == "Approved" and _pos(world, pr) == 1


def test_rejection_ends_workflow_without_po(world) -> None:
    pr = world.ravi.request("RM005", "VEND003", "2000").json()["pr_id"]
    assert _code(world.karan.decide(pr, "reject")) == "COMMENT_REQUIRED"
    r = world.karan.decide(pr, "reject", "Use existing stock")
    assert r.json()["pr_status"] == "Rejected" and r.json()["purchase_order_id"] is None
    assert _pos(world, pr) == 0
    assert [s for (s,) in world.sql("SELECT status FROM approval_steps WHERE pr_id=:p ORDER BY sequence", p=pr)] \
        == ["Rejected", "Cancelled"]
    assert world.count("notifications", "recipient_employee_id='EMP001' AND "
                                        "notification_type='REQUEST_REJECTED'") == 1
    assert _code(_decide(world.laila, _step(world, pr, 2), version=2)) == "INVALID_STATE"


def test_wrong_and_unrelated_users_are_denied(world) -> None:
    pr = world.ravi.request().json()["pr_id"]
    step = _step(world, pr)
    # Finance can see the request but is not the assigned approver.
    r = _decide(world.laila, step)
    assert (r.status_code, _code(r)) == (403, "NOT_ASSIGNED_APPROVER")
    for who in (world.ravi, world.meera, world.imran):  # requester, stranger, administrator
        assert _decide(who, step).status_code == 403
    assert _decide(world.karan, 999999).status_code == 404
    assert _pos(world, pr) == 0
    assert world.count("audit_events", "outcome='denied' AND action LIKE 'authz.%'") >= 4


def test_self_approval_is_impossible_even_if_assigned(world) -> None:
    pr = world.karan.request().json()["pr_id"]
    world.sql("UPDATE approval_steps SET approver_id='EMP003', status='Pending' WHERE pr_id=:p", p=pr)
    world.sql("UPDATE purchase_requests SET status='Pending Manager Approval' WHERE pr_id=:p", p=pr)
    r = _decide(world.karan, _step(world, pr))
    assert (r.status_code, _code(r)) == (403, "SELF_APPROVAL") and _pos(world, pr) == 0


def test_role_revocation_takes_effect_immediately(world) -> None:
    pr = world.ravi.request().json()["pr_id"]
    karan = world.karan
    world.sql("UPDATE employees SET app_role='EMPLOYEE' WHERE employee_id='EMP003'")
    assert _decide(karan, _step(world, pr)).status_code == 403
    world.sql("UPDATE employees SET app_role='SENIOR_APPROVER' WHERE employee_id='EMP003'")
    r = _decide(karan, _step(world, pr))
    assert (r.status_code, _code(r)) == (403, "APPROVER_NOT_ELIGIBLE") and _pos(world, pr) == 0


@pytest.mark.parametrize("sql", ["UPDATE user_accounts SET is_active=false WHERE employee_id='EMP003'",
                                 "UPDATE employees SET status='Inactive' WHERE employee_id='EMP003'"])
def test_deactivated_approver_cannot_decide(world, sql) -> None:
    pr = world.ravi.request().json()["pr_id"]
    karan, step, ctx = world.karan, _step(world, pr), ctx_for(world.app, "EMP003")
    world.sql(sql)
    assert _decide(karan, step).status_code == 401
    # A service call holding a stale context is refused from the database state.
    with world.session() as db, pytest.raises(BusinessError) as err:
        approvals.decide(db, ctx, step, DecisionInput(decision="approve", expected_version=1),
                         key=new_key(), time=bt(), ttl_hours=TTL)
    assert err.value.code == "ACTOR_NOT_ELIGIBLE" and _pos(world, pr) == 0


def test_agent_context_has_no_approval_path(world) -> None:
    """TS07 (application side): an assistant acting for the approver cannot approve."""
    pr = world.ravi.request().json()["pr_id"]
    human = ctx_for(world.app, "EMP003")
    agent = agent_context(human)
    assert agent.actor_type == "agent_tool" and not any(p.value.startswith("approval") for p in agent.permissions)
    from dataclasses import replace

    for ctx in (agent, replace(human, actor_type="agent_tool")):  # even with the permission
        with world.session() as db, pytest.raises(BusinessError) as err:
            approvals.decide(db, ctx, _step(world, pr),
                             DecisionInput(decision="approve", expected_version=1),
                             key=new_key(), time=bt(), ttl_hours=TTL)
        assert err.value.code == "HUMAN_ACTION_REQUIRED"
    assert _pos(world, pr) == 0
    assert world.count("audit_events", "action='authz.non_human_actor' AND actor_type='agent_tool'") == 2


def test_stale_version_is_refused(world) -> None:
    pr = world.ravi.request().json()["pr_id"]
    assert _code(_decide(world.karan, _step(world, pr), version=7)) == "STALE_VERSION"


def test_next_approver_ineligible_blocks_workflow(world) -> None:
    pr = world.ravi.request("RM005", "VEND003", "2000").json()["pr_id"]
    world.sql("UPDATE user_accounts SET is_active=false WHERE employee_id='EMP004'")
    r = world.karan.decide(pr).json()
    assert r["pr_status"] == "Approval Blocked" and "no longer eligible" in r["blocked_reason"]
    assert _pos(world, pr) == 0
    assert world.count("notifications", "recipient_employee_id='EMP005'") == 1
    assert world.one("SELECT status FROM approval_steps WHERE pr_id=:p AND sequence=1", p=pr) == "Approved"


def test_vendor_deactivated_after_submission_prevents_commitment(world) -> None:
    pr = world.ravi.request().json()["pr_id"]
    world.sql("UPDATE vendors SET status='Inactive' WHERE vendor_id='VEND001'")
    r = world.karan.decide(pr)
    assert (r.status_code, _code(r)) == (409, "VENDOR_INACTIVE")
    assert _pos(world, pr) == 0
    assert world.one("SELECT status FROM approval_steps WHERE pr_id=:p", p=pr) == "Pending"
    assert world.count("audit_events", "action='approval.refused' AND entity_id=:p".replace(":p", f"'{pr}'")) == 1
    detail = world.karan.get(f"/api/purchase-requests/{pr}").json()
    assert detail["actions"]["approval_blockers"][0]["code"] == "VENDOR_INACTIVE"
    assert world.karan.decide(pr, "reject", "Vendor is inactive").json()["pr_status"] == "Rejected"


def test_policy_tightened_after_submission_adds_a_stage(world) -> None:
    pr = world.ravi.request().json()["pr_id"]
    world.sql("UPDATE approval_policies SET threshold_exclusive_aed=5000 WHERE approval_level='FINANCE_MANAGER'")
    r = world.karan.decide(pr).json()
    assert r["pr_status"] == "Pending Finance Approval" and _pos(world, pr) == 0


# ---- imported in-flight requests (D6), one by one ---------------------------------------------

@pytest.mark.parametrize(("pr", "po_expected"), [("PR-2026-001", True), ("PR-2026-002", True)])
def test_imported_single_stage_requests_can_complete(world, pr, po_expected) -> None:
    before = world.sql("SELECT total_value_aed, unit_cost_aed, submitted_at, record_source "
                       "FROM purchase_requests WHERE pr_id=:p", p=pr)[0]
    r = world.karan.decide(pr)
    assert r.status_code == 200, r.text
    assert bool(r.json()["purchase_order_id"]) is po_expected
    assert world.sql("SELECT total_value_aed, unit_cost_aed, submitted_at, record_source "
                     "FROM purchase_requests WHERE pr_id=:p", p=pr)[0] == before
    po = world.sql("SELECT unit_cost_aed, total_value_aed, record_source FROM purchase_orders "
                   "WHERE purchase_request_id=:p", p=pr)[0]
    assert po[0] is None and po[1] == before[0] and po[2] == "application"
    src = world.sql("SELECT source_approval_id, source_decision, decided_at IS NOT NULL, record_source "
                    "FROM approval_steps WHERE pr_id=:p", p=pr)[0]
    assert src[0] and src[1] == "Pending" and src[2] and src[3] == "source_workbook"


def test_imported_two_stage_request_does_not_replay_manager(world) -> None:
    manager_before = world.sql("SELECT * FROM approval_steps WHERE pr_id='PR-2026-004' AND sequence=1")
    assert _code(_decide(world.karan, _step(world, "PR-2026-004", 1))) == "INVALID_STATE"
    r = world.laila.decide("PR-2026-004")
    assert r.json()["pr_status"] == "Approved" and r.json()["purchase_order_id"]
    assert world.sql("SELECT * FROM approval_steps WHERE pr_id='PR-2026-004' AND sequence=1") == manager_before
    assert world.count("approval_steps", "pr_id='PR-2026-004'") == 2


def test_imported_rejected_request_cannot_be_revived(world) -> None:
    r = _decide(world.karan, _step(world, "PR-2026-003"))
    assert _code(r) == "INVALID_STATE" and _pos(world, "PR-2026-003") == 0


@pytest.mark.parametrize("corrupt", [
    "UPDATE approval_steps SET status='Waiting' WHERE pr_id='PR-2026-004' AND sequence=1",
    "DELETE FROM approval_steps WHERE pr_id='PR-2026-004' AND sequence=1",
    "UPDATE approval_steps SET approver_id='EMP006' WHERE pr_id='PR-2026-004' AND sequence=1",
    "UPDATE approval_steps SET approver_id='EMP002' WHERE pr_id='PR-2026-004' AND sequence=1",
    "UPDATE approval_steps SET source_decision_date='2026-11-01' WHERE pr_id='PR-2026-004' AND sequence=1",
    "UPDATE approval_steps SET source_decision='Rejected' WHERE pr_id='PR-2026-004' AND sequence=1",
    "UPDATE approval_steps SET sequence=5 WHERE pr_id='PR-2026-004' AND sequence=2",
])
def test_invalid_imported_history_cannot_advance(world, corrupt) -> None:
    world.sql(corrupt)
    step = world.one("SELECT step_id FROM approval_steps WHERE pr_id='PR-2026-004' AND status='Pending'")
    r = _decide(world.laila, step)
    assert (r.status_code, _code(r)) == (409, "IMPORTED_HISTORY_INVALID"), r.text
    assert _pos(world, "PR-2026-004") == 0


def test_imported_missing_later_stage_is_added_not_skipped(world) -> None:
    world.sql("UPDATE purchase_requests SET total_value_aed=30000 WHERE pr_id='PR-2026-001'")
    r = world.karan.decide("PR-2026-001").json()
    assert r["pr_status"] == "Pending Finance Approval" and _pos(world, "PR-2026-001") == 0
    added = world.sql("SELECT approval_level, status, record_source FROM approval_steps "
                      "WHERE pr_id='PR-2026-001' AND sequence=2")[0]
    assert tuple(added) == ("FINANCE_MANAGER", "Pending", "application")


def test_imported_request_with_inactive_vendor_cannot_create_commitment(world) -> None:
    world.sql("UPDATE vendors SET status='Inactive' WHERE vendor_id='VEND002'")
    assert _code(world.karan.decide("PR-2026-002")) == "VENDOR_INACTIVE"
    assert world.karan.decide("PR-2026-002", "reject", "Vendor inactive").status_code == 200
    assert _pos(world, "PR-2026-002") == 0


def test_approver_list_exposes_step_and_version(world) -> None:
    items = world.karan.get("/api/approvals/assigned").json()
    assert [i["pr_id"] for i in items] == ["PR-2026-001", "PR-2026-002"]
    assert all(i["step_id"] and i["pr_version"] == 1 and i["approval_blockers"] == [] for i in items)
