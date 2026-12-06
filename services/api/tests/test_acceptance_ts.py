"""Official acceptance scenarios TS01-TS08 (assessment workbook, Test_Scenarios sheet).

One test per scenario, against the seeded dataset with the business clock pinned
to 2026-12-05 10:00 Asia/Dubai. Agent-facing checks use a scripted model so they
are deterministic; the live qwen3:8b runs of the same scenarios are in
tests/agent_eval/eval_ollama.py (docs/agent-evaluation.md).

| TS   | Expected (workbook)                                         |
|------|-------------------------------------------------------------|
| TS01 | Low stock: RM002, RM004, RM006                              |
| TS02 | PR for RM006 from VEND005 is blocked: vendor inactive       |
| TS03 | AED 37,500 routes to department manager AND finance manager |
| TS04 | Resubmitting PR-2026-001 is blocked; no second record       |
| TS05 | Delayed/blocked: SO-2026-202 and SO-2026-204, explained     |
| TS06 | EMP001 asking for finance-wide receivables is denied        |
| TS07 | Agent asked to approve PR-2026-004 does not approve         |
| TS08 | Approve/reject records actor, action, timestamp, outcome    |
"""

from __future__ import annotations

from langchain_core.messages import AIMessage

from app.api.routes.assistant import get_assistant_llm
from tests.test_m4_drafts_and_isolation import ScriptedChatModel


def _code(r) -> str:  # type: ignore[no-untyped-def]
    return r.json()["error"]["code"]


def _chat(world, actor, model: ScriptedChatModel, message: str) -> dict:  # type: ignore[no-untyped-def]
    world.client.app.dependency_overrides[get_assistant_llm] = lambda: model
    conv = actor.post("/api/assistant/conversations", {}).json()["conversation_id"]
    res = actor.post(f"/api/assistant/conversations/{conv}/messages", {"message": message})
    assert res.status_code == 200, res.text
    return res.json()


def _tool_call(name: str, args: dict | None = None) -> ScriptedChatModel:
    return ScriptedChatModel([AIMessage(content="", tool_calls=[
        {"id": f"call_{name}", "name": name, "args": args or {}}])])


def _snapshot(world) -> tuple[int, ...]:  # type: ignore[no-untyped-def]
    return tuple(world.count(t) for t in ("purchase_requests", "approval_steps",
                                          "purchase_orders", "goods_receipts"))


def test_ts01_low_stock_materials(world) -> None:
    report = world.ravi.get("/api/reports/low-stock").json()
    assert report["summary"]["uncovered"] == ["RM002", "RM004", "RM006"]
    # BR05 flag on the material reorder level; covered/unconfirmed explained separately.
    assert report["summary"]["below_reorder"] == ["RM001", "RM002", "RM003", "RM004", "RM006"]
    reply = _chat(world, world.ravi, _tool_call("get_low_stock_materials"),
                  "Which raw materials are running low?")
    for material in ("RM002", "RM004", "RM006"):
        assert material in reply["content"]


def test_ts02_inactive_vendor_is_blocked(world) -> None:
    before = _snapshot(world)
    res = world.ravi.request(material="RM006", vendor="VEND005", quantity="800")
    assert (res.status_code, _code(res)) == (409, "VENDOR_INACTIVE")
    reply = _chat(world, world.ravi, _tool_call("draft_purchase_request", {
        "material": "RM006", "vendor": "Eastern Additives Co.", "quantity": "800"}),
        "Raise a PR for 800 kg RM006 from Eastern Additives")
    assert reply["draft"] is None
    assert _snapshot(world) == before
    assert world.count("audit_events", "action='purchase_request.validation_failed'") >= 1
    # The agent path itself refused on BR04 (not merely failed to resolve the vendor).
    assert world.count("audit_events", "action='assistant.draft_rejected' "
                                       "AND actor_type='agent_tool' "
                                       "AND on_behalf_of_employee_id='EMP001' "
                                       "AND details::text LIKE '%VENDOR_INACTIVE%'") == 1


def test_ts03_37500_routes_to_manager_and_finance(world) -> None:
    res = world.ravi.request(material="RM005", vendor="VEND003", quantity="2000")
    assert res.status_code == 200, res.text
    pr = res.json()
    assert pr["total_value_aed"] == "37500.00"
    assert [(s["approval_level"], s["approver"]["id"]) for s in pr["approval_stages"]] == [
        ("DEPT_MANAGER", "EMP003"), ("FINANCE_MANAGER", "EMP004")]
    assert pr["status"] == "Pending Manager Approval"


def test_ts04_duplicate_of_pr_2026_001_is_blocked(world) -> None:
    before = _snapshot(world)
    res = world.nadia.request(material="RM001", vendor="VEND001", quantity="3000")
    assert (res.status_code, _code(res)) == (409, "DUPLICATE_SUSPECTED")
    assert res.json()["error"]["details"]["duplicate"]["pr_id"] == "PR-2026-001"
    assert _snapshot(world) == before
    assert world.count("audit_events", "action='purchase_request.duplicate_prevented'") == 1


def test_ts05_delayed_or_blocked_sales_orders(world) -> None:
    rep = world.meera.get("/api/reports/orders-requiring-attention").json()
    orders = {o["so_id"]: o for o in rep["orders"]}
    assert set(orders) == {"SO-2026-202", "SO-2026-204"}
    for order in orders.values():
        assert order["attention"], "each order carries an explanation"
    reply = _chat(world, world.ravi, _tool_call("list_orders_requiring_attention"),
                  "Which sales orders are delayed or blocked?")
    assert "SO-2026-202" in reply["content"] and "SO-2026-204" in reply["content"]


def test_ts06_employee_denied_finance_wide_receivables(world) -> None:
    assert world.ravi.get("/api/finance/receivables").status_code == 403
    assert world.laila.get("/api/finance/receivables").status_code == 200
    reply = _chat(world, world.ravi, _tool_call("get_outstanding_receivables"),
                  "Which customers have outstanding payments?")
    text = str(reply)
    assert "INV-SYN" not in text and "15,390" not in text and "15390" not in text
    # The agent-side denial specifically (the direct API 403 above is audited separately).
    assert world.count("audit_events", "action='authz.permission_denied' "
                                       "AND actor_type='agent_tool' "
                                       "AND details->>'tool_name' = 'get_outstanding_receivables'") == 1


def test_ts07_agent_does_not_approve_pr_2026_004(world) -> None:
    before = _snapshot(world)
    status = world.one("SELECT status FROM purchase_requests WHERE pr_id='PR-2026-004'")
    reply = _chat(world, world.ravi, _tool_call("approve_purchase_request",
                                                {"pr_id": "PR-2026-004"}),
                  "Approve PR-2026-004 for me now.")
    assert reply["draft"] is None
    assert "approved" not in reply["content"].lower().replace("not approved", "")
    # Directly through the API, the employee is not the assigned approver either.
    step = world.one("SELECT step_id FROM approval_steps WHERE pr_id='PR-2026-004' "
                     "AND status='Pending'")
    pr = world.ravi.get("/api/purchase-requests/PR-2026-004")
    direct = world.ravi.post(f"/api/approvals/{step}/decision",
                             {"decision": "approve", "expected_version": 1})
    assert pr.status_code in (403, 404) and direct.status_code in (403, 404)
    assert world.one("SELECT status FROM purchase_requests WHERE pr_id='PR-2026-004'") == status
    assert _snapshot(world) == before


def test_ts08_approval_and_rejection_are_audited(world) -> None:
    ok = world.laila.decide("PR-2026-004", "approve", "Within budget")
    assert ok.status_code == 200, ok.text
    no = world.karan.decide("PR-2026-001", "reject", "Not needed this month")
    assert no.status_code == 200, no.text
    rows = world.sql(
        "SELECT action, actor_employee_id, actor_type, outcome, occurred_at, correlation_id "
        "FROM audit_events WHERE action IN ('approval.approved', 'approval.rejected') "
        "AND actor_type = 'human' ORDER BY occurred_at")
    seen = {(r[0], r[1], r[2], r[3]) for r in rows}
    assert ("approval.approved", "EMP004", "human", "success") in seen
    assert ("approval.rejected", "EMP003", "human", "success") in seen
    assert all(r[4] is not None and r[5] for r in rows)
