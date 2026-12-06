"""M5 hardening regressions.

1. Durable goods-receipt deduplication beyond the idempotency TTL (risk R21).
2. Transaction-level protection of the financial terms a person confirmed on an
   assistant draft (values re-derived under row locks inside the write).
3. Agent conversation and record isolation, end to end through the chat API.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.api.routes.assistant import get_assistant_llm
from app.services import purchasing
from tests.m3 import new_key
from tests.test_m4_drafts_and_isolation import (
    ScriptedChatModel,
    _draft_call_model,
    _stage_draft_via_api,
)


def _code(r) -> str:  # type: ignore[no-untyped-def]
    return r.json()["error"]["code"]


def _approved_po(world, quantity: str = "2500") -> str:  # type: ignore[no-untyped-def]
    pr = world.ravi.request(quantity=quantity).json()["pr_id"]  # RM002, one stage
    return world.karan.decide(pr).json()["purchase_order_id"]


def _receive(actor, po: str, qty: str, *, key: str):  # type: ignore[no-untyped-def]
    return actor.post(f"/api/purchase-orders/{po}/receipts",
                      {"quantity": qty, "unit": "KG", "inventory_id": "INV002"}, key=key)


def _expire_idempotency(world, key: str) -> None:  # type: ignore[no-untyped-def]
    """Age the stored record past its TTL, as 7+ days of elapsed time would."""
    with world.owner.begin() as c:
        c.execute(text("UPDATE idempotency_records SET created_at = now() - interval '30 days', "
                       "expires_at = now() - interval '23 days' WHERE idempotency_key = :k"),
                  {"k": key})


# ---- 1. Goods receipt: durable deduplication (R21) ---------------------------------------


def test_replayed_receipt_after_idempotency_expiry_is_refused(world) -> None:
    po = _approved_po(world)
    key = new_key()
    first = _receive(world.nadia, po, "1000", key=key)
    assert first.status_code == 200, first.text
    assert world.stock("INV002") == Decimal("1850")
    assert world.one("SELECT operation_key FROM goods_receipts") == key

    # Within the TTL the stored result is replayed (unchanged behaviour).
    replay = _receive(world.nadia, po, "1000", key=key)
    assert replay.status_code == 200 and replay.json() == first.json()

    _expire_idempotency(world, key)
    late = _receive(world.nadia, po, "1000", key=key)
    assert late.status_code == 409, late.text
    assert _code(late) == "RECEIPT_ALREADY_POSTED"
    assert late.json()["error"]["details"]["receipt_id"] == first.json()["receipt_id"]

    # Nothing moved: one receipt, one movement, stock and PO unchanged, ledger consistent.
    assert world.count("goods_receipts") == 1
    assert world.count("inventory_movements", "movement_type='GOODS_RECEIPT'") == 1
    assert world.stock("INV002") == Decimal("1850")
    assert world.one("SELECT quantity_received FROM purchase_orders WHERE po_id = :p",
                     p=po) == Decimal("1000")
    assert world.ledger_mismatches() == []
    assert world.count("audit_events", "action='goods_receipt.duplicate_prevented'") == 1


def test_expired_key_reused_with_different_quantity_is_still_refused(world) -> None:
    po = _approved_po(world)
    key = new_key()
    assert _receive(world.nadia, po, "500", key=key).status_code == 200
    _expire_idempotency(world, key)
    other = _receive(world.nadia, po, "700", key=key)
    assert (other.status_code, _code(other)) == (409, "RECEIPT_ALREADY_POSTED")
    assert world.count("goods_receipts") == 1 and world.stock("INV002") == Decimal("1350")


def test_genuine_second_partial_receipt_with_new_key_still_posts(world) -> None:
    po = _approved_po(world)
    assert _receive(world.nadia, po, "1000", key=new_key()).status_code == 200
    second = _receive(world.nadia, po, "1000", key=new_key())
    assert second.status_code == 200, second.text
    assert second.json()["po_status"] == "Partially Received"
    assert world.count("goods_receipts") == 2 and world.stock("INV002") == Decimal("2850")


def test_database_constraint_backs_the_operation_key(world) -> None:
    po = _approved_po(world)
    key = new_key()
    assert _receive(world.nadia, po, "100", key=key).status_code == 200
    with pytest.raises(IntegrityError) as err, world.owner.begin() as c:
        c.execute(text(
            "INSERT INTO goods_receipts (po_id, inventory_id, quantity, received_by, received_at, "
            "operation_key, record_source) VALUES (:p, 'INV002', 100, 'EMP002', now(), :k, "
            "'application')"), {"p": po, "k": key})
    assert "uq_goods_receipts_po_operation_key" in str(err.value)


def test_same_key_from_a_different_clerk_is_a_separate_receipt(world) -> None:
    """Idempotency keys are per user, so the durable key is scoped per posting clerk."""
    po = _approved_po(world)
    key = "shared-client-key-0001"
    assert _receive(world.nadia, po, "100", key=key).status_code == 200
    other = _receive(world.karan, po, "100", key=key)  # Procurement manager, also receiving staff
    assert other.status_code == 200, other.text
    assert world.count("goods_receipts") == 2 and world.stock("INV002") == Decimal("1050")


# ---- 2. Confirmed financial terms are enforced inside the write transaction ---------------


def _change_after_freshness_check(monkeypatch, world, statement: str) -> None:  # type: ignore[no-untyped-def]
    """Apply ``statement`` right after confirm's (unlocked) freshness preview passes,
    i.e. in the window before ``purchasing.submit`` takes its locks."""
    real_preview = purchasing.preview

    def preview_then_change(*args, **kwargs):  # type: ignore[no-untyped-def]
        result = real_preview(*args, **kwargs)
        with world.owner.begin() as c:
            c.execute(text(statement))
        return result

    monkeypatch.setattr(purchasing, "preview", preview_then_change)


def test_price_change_after_freshness_check_cannot_create_pr_on_unconfirmed_terms(
        world, monkeypatch) -> None:
    before = world.count("purchase_requests")
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    draft = reply["draft"]
    assert draft["total_value_aed"] == "14100.00"

    _change_after_freshness_check(
        monkeypatch, world, "UPDATE raw_materials SET unit_cost_aed = 20.00 "
                            "WHERE material_id = 'RM002'")
    res = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm",
                          {"draft_id": draft["draft_id"]})
    assert res.status_code == 409, res.text
    assert _code(res) == "CONFIRMED_TERMS_CHANGED"
    assert set(res.json()["error"]["details"]["changed"]) >= {"unit_cost_aed", "total_value_aed",
                                                              "stages"}
    assert world.count("purchase_requests") == before
    assert world.count("idempotency_records",
                       f"idempotency_key = 'draft-{draft['draft_id']}'") == 0
    assert world.count("audit_events",
                       "action='purchase_request.confirmed_terms_changed'") == 1

    # The draft is now stale: a second click cannot submit it either.
    monkeypatch.undo()
    again = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm",
                            {"draft_id": draft["draft_id"]})
    assert (again.status_code, _code(again)) == (409, "DRAFT_STALE")
    assert world.count("purchase_requests") == before


def test_approver_change_after_freshness_check_is_refused(world, monkeypatch) -> None:
    """Routing is part of the confirmed terms: a different approver is not what was shown."""
    before = world.count("purchase_requests")
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    _change_after_freshness_check(
        monkeypatch, world, "UPDATE employees SET status = 'Inactive' WHERE employee_id = 'EMP003'")
    res = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm",
                          {"draft_id": reply["draft"]["draft_id"]})
    assert (res.status_code, _code(res)) == (409, "CONFIRMED_TERMS_CHANGED")
    assert "stages" in res.json()["error"]["details"]["changed"]
    assert world.count("purchase_requests") == before


def test_unchanged_terms_still_submit_and_record_confirmed_values(world) -> None:
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    res = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm",
                          {"draft_id": reply["draft"]["draft_id"]})
    assert res.status_code == 200, res.text
    pr = res.json()["purchase_request"]
    assert pr["total_value_aed"] == reply["draft"]["total_value_aed"] == "14100.00"
    assert pr["unit_cost_aed"] == reply["draft"]["unit_cost_aed"]
    assert [s["approver"]["id"] for s in pr["approval_stages"]] == \
        [s["approver"]["id"] for s in reply["draft"]["approval_stages"]]


def test_transient_submit_refusal_keeps_draft_confirmable(world, monkeypatch) -> None:
    """A lock timeout is not a change of terms: the same draft can be confirmed on retry."""
    from app.services.commands import BusinessError

    before = world.count("purchase_requests")
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    draft_id = reply["draft"]["draft_id"]
    real_submit = purchasing.submit
    calls = {"n": 0}

    def busy_once(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] == 1:
            raise BusinessError("CONCURRENT_MODIFICATION",
                                "Another change is in progress on this record; retry")
        return real_submit(*args, **kwargs)

    monkeypatch.setattr(purchasing, "submit", busy_once)
    first = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm",
                            {"draft_id": draft_id})
    assert (first.status_code, _code(first)) == (409, "CONCURRENT_MODIFICATION")
    assert world.count("purchase_requests") == before
    retry = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm",
                            {"draft_id": draft_id})
    assert retry.status_code == 200, retry.text
    assert world.count("purchase_requests") == before + 1


def test_confirmed_terms_reject_incomplete_preview() -> None:
    preview = purchasing.PurchaseRequestPreview(
        can_submit=False, issues=[], warnings=[], material=None, vendor=None,
        quantity=Decimal("1"), unit="KG", unit_cost_aed=None, total_value_aed=None,
        approval_stages=[], would_be_blocked=False, duplicate=None, availability=None)
    with pytest.raises(ValueError):
        purchasing.ConfirmedTerms.from_preview(preview)


# ---- 3. Agent isolation, end to end through the chat API ----------------------------------


def test_agent_cannot_read_another_employees_purchase_request(world) -> None:
    """EMP001 asks the agent about EMP002's PR-2026-001: nothing about it may leak."""
    model = ScriptedChatModel([AIMessage(content="", tool_calls=[{
        "id": "call_pr", "name": "get_purchase_request_status",
        "args": {"pr_id": "PR-2026-001"}}])])
    world.client.app.dependency_overrides[get_assistant_llm] = lambda: model
    conv = world.ravi.post("/api/assistant/conversations", {}).json()["conversation_id"]
    res = world.ravi.post(f"/api/assistant/conversations/{conv}/messages",
                          {"message": "Show me PR-2026-001"})
    assert res.status_code == 200, res.text
    reply = res.json()
    body = str([reply["content"], reply["tool_results"], reply["record_refs"]])
    # PR-2026-001 is Nadia's 3,000 kg RM001 request from VEND001.
    for leaked in ("3000", "3,000", "Nadia", "RM001", "Pending Manager Approval"):
        # searched in the answer, tool results and record links only (not latency figures)
        assert leaked not in body, leaked
    assert world.count("audit_events", "action='authz.resource_out_of_scope' "
                                       "AND actor_employee_id='EMP001' "
                                       "AND entity_id='PR-2026-001'") >= 1


def test_conversation_ids_are_not_usable_across_users(world) -> None:
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    draft_id = reply["draft"]["draft_id"]
    before = world.count("purchase_requests")
    for path, body in ((f"/api/assistant/conversations/{conv_id}/confirm", {"draft_id": draft_id}),
                       (f"/api/assistant/conversations/{conv_id}/cancel", {"draft_id": draft_id}),
                       (f"/api/assistant/conversations/{conv_id}/messages", {"message": "hi"})):
        other = world.nadia.post(path, body)
        assert other.status_code == 404, (path, other.text)
    assert world.nadia.get(f"/api/assistant/conversations/{conv_id}").status_code == 404
    assert world.count("purchase_requests") == before
    # Ravi's draft is untouched and still confirmable by Ravi alone.
    ok = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm", {"draft_id": draft_id})
    assert ok.status_code == 200, ok.text


# ---- 4. Microsoft integration boundary: stubs never fake success --------------------------


@pytest.mark.parametrize("call", [
    lambda m: m.GraphMailboxSource().list_messages(),
    lambda m: m.GraphMailboxSource().get_message("x"),
    lambda m: m.SharePointDocumentSource().search("policy", limit=5),
    lambda m: m.TeamsNotificationChannel().send(recipient="a", subject="b", body="c"),
    lambda m: m.GraphMailNotificationChannel().send(recipient="a", subject="b", body="c"),
    lambda m: m.DataverseErpGateway().get_record("purchase_request", "PR-2026-001"),
])
def test_microsoft_adapters_refuse_with_not_configured(call) -> None:  # type: ignore[no-untyped-def]
    from app.integrations import microsoft

    with pytest.raises(microsoft.IntegrationNotConfigured) as err:
        call(microsoft)
    assert err.value.status_code == 503 and err.value.code == "INTEGRATION_NOT_CONFIGURED"
    assert "not connected" in err.value.message


def test_integration_status_table_is_honest() -> None:
    from app.integrations.microsoft import INTEGRATIONS

    by_system = {i.system: i.status for i in INTEGRATIONS}
    for system in ("Microsoft Graph", "Entra ID", "Dynamics 365 / Dataverse"):
        assert by_system[system] == "architecture_only"
    for system in ("Outlook mailbox", "SharePoint policy library", "Teams / email notifications"):
        assert by_system[system] == "simulated"
