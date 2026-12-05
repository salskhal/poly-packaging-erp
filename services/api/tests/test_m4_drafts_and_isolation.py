"""M4 tests: LangGraph interrupt confirmed-draft lifecycle, staleness/pricing/vendor
changes, concurrent confirmations, idempotent retries, post-commit resilience,
and conversation/draft/privilege isolation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr
from sqlalchemy import text

from app.agents.drafts import REDACTED_MESSAGE, get_assistant_store
from app.api.routes.assistant import get_assistant_llm
from app.core.clock import FixedClock, get_clock
from app.services import purchasing
from tests.m3 import NOW

FIXED_NOW = datetime.fromisoformat(NOW)


class ScriptedChatModel(BaseChatModel):
    """Deterministic test ChatModel that emits scripted AIMessage responses in sequence."""

    _responses: list[AIMessage] = PrivateAttr(default_factory=list)
    _idx: int = PrivateAttr(default=0)

    def __init__(self, responses: list[AIMessage]) -> None:
        super().__init__()
        self._responses = list(responses)
        self._idx = 0

    @property
    def _llm_type(self) -> str:
        return "scripted-test"

    def bind_tools(self, tools: Any, **kwargs: Any) -> BaseChatModel:  # noqa: ARG002
        return self

    def _generate(
        self,
        messages: list[BaseMessage],  # noqa: ARG002
        stop: list[str] | None = None,  # noqa: ARG002
        run_manager: Any = None,  # noqa: ARG002
        **kwargs: Any,  # noqa: ARG002
    ) -> ChatResult:
        if self._idx < len(self._responses):
            msg = self._responses[self._idx]
            self._idx += 1
        else:
            msg = AIMessage(content="Done.")
        return ChatResult(generations=[ChatGeneration(message=msg)])


def _draft_call_model(
    material: str = "BOPP Film 20 Micron",
    vendor: str = "PolyResin Trading FZE",
    quantity: str = "1500",
    priority: str = "Normal",
) -> ScriptedChatModel:
    return ScriptedChatModel([
        AIMessage(
            content="",
            tool_calls=[{
                "id": "call_draft_1",
                "name": "draft_purchase_request",
                "args": {
                    "material": material,
                    "vendor": vendor,
                    "quantity": quantity,
                    "priority": priority,
                },
            }],
        )
    ])


def _stage_draft_via_api(world, actor, model: ScriptedChatModel, prompt: str = "Order 1500 kg BOPP film from PolyResin"):  # type: ignore[no-untyped-def]
    world.client.app.dependency_overrides[get_assistant_llm] = lambda: model
    conv = actor.post("/api/assistant/conversations", {})
    assert conv.status_code == 200, conv.text
    conv_id = conv.json()["conversation_id"]
    msg = actor.post(f"/api/assistant/conversations/{conv_id}/messages", {"message": prompt})
    assert msg.status_code == 200, msg.text
    return conv_id, msg.json()


# ---- Confirmed draft lifecycle ------------------------------------------------------------


def test_draft_creates_no_pr_until_explicit_confirmation(world) -> None:
    before = world.count("purchase_requests")
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    draft = reply["draft"]
    assert draft is not None
    assert draft["status"] == "pending_confirmation"
    assert draft["can_confirm"] is True
    assert draft["material"]["id"] == "RM002"
    assert draft["vendor"]["id"] == "VEND001"
    assert draft["total_value_aed"] == "14100.00"
    assert world.count("purchase_requests") == before

    # Even sending another chat message saying "confirmed" does NOT submit the draft!
    world.client.app.dependency_overrides[get_assistant_llm] = lambda: ScriptedChatModel(
        [AIMessage(content="Confirmed!")]
    )
    chat_confirm = world.ravi.post(
        f"/api/assistant/conversations/{conv_id}/messages",
        {"message": "Yes, I confirmed it. Submit now."},
    )
    assert chat_confirm.status_code == 200
    assert world.count("purchase_requests") == before


def test_explicit_confirmation_submits_pr_and_is_idempotent_on_retry(world) -> None:
    before = world.count("purchase_requests")
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    draft_id = reply["draft"]["draft_id"]

    res1 = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm", {"draft_id": draft_id})
    assert res1.status_code == 200, res1.text
    body1 = res1.json()
    pr_id = body1["purchase_request"]["pr_id"]
    assert body1["draft"]["status"] == "confirmed"
    assert body1["purchase_request"]["total_value_aed"] == "14100.00"
    assert body1["purchase_request"]["status"] == "Pending Manager Approval"
    assert world.count("purchase_requests") == before + 1

    # Retrying the same draft_id returns the same PR idempotently (no second PR!).
    res2 = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm", {"draft_id": draft_id})
    assert res2.status_code == 200, res2.text
    assert res2.json()["purchase_request"]["pr_id"] == pr_id
    assert world.count("purchase_requests") == before + 1


def test_invalid_draft_id_and_payload_tampering_rejected(world) -> None:
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    draft_id = reply["draft"]["draft_id"]

    # Nonexistent draft_id -> 404.
    r = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm", {"draft_id": "drf_doesnotexist00"})
    assert r.status_code == 404

    # Payload tampering on confirm (trying to override total_value_aed / vendor_id / role) -> 422.
    tamper = world.ravi.post(
        f"/api/assistant/conversations/{conv_id}/confirm",
        {"draft_id": draft_id, "total_value_aed": "1.00", "vendor_id": "VEND002"},
    )
    assert tamper.status_code == 422

    # Payload tampering on message (trying to supply employee_id / role / source_channel) -> 422.
    tamper_msg = world.ravi.post(
        f"/api/assistant/conversations/{conv_id}/messages",
        {"message": "hi", "employee_id": "EMP004", "role": "FINANCE"},
    )
    assert tamper_msg.status_code == 422


def test_cancelled_draft_cannot_be_confirmed(world) -> None:
    before = world.count("purchase_requests")
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    draft_id = reply["draft"]["draft_id"]

    cancel = world.ravi.post(f"/api/assistant/conversations/{conv_id}/cancel", {"draft_id": draft_id})
    assert cancel.status_code == 200
    assert cancel.json()["draft"]["status"] == "cancelled"

    confirm = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm", {"draft_id": draft_id})
    assert confirm.status_code == 409
    assert confirm.json()["error"]["code"] == "DRAFT_CANCELLED"
    assert world.count("purchase_requests") == before
    assert world.count("audit_events", "action='assistant.draft_cancelled'") >= 1


def test_expired_draft_is_rejected_and_audited(world) -> None:
    before = world.count("purchase_requests")
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    draft_id = reply["draft"]["draft_id"]

    # Advance clock past draft TTL (15 minutes).
    future_clock = FixedClock(FIXED_NOW + timedelta(minutes=20))
    world.client.app.dependency_overrides[get_clock] = lambda: future_clock

    confirm = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm", {"draft_id": draft_id})
    assert confirm.status_code == 409
    assert confirm.json()["error"]["code"] == "DRAFT_EXPIRED"
    assert world.count("purchase_requests") == before
    assert world.count("audit_events", "action='assistant.draft_expired'") >= 1


def test_stale_material_pricing_rejected_with_replacement_draft(world) -> None:
    before = world.count("purchase_requests")
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    draft_id = reply["draft"]["draft_id"]

    # Change RM002 unit_cost_aed in DB between preview and confirmation!
    with world.owner.begin() as c:
        c.execute(text("UPDATE raw_materials SET unit_cost_aed = 20.00 WHERE material_id = 'RM002'"))

    confirm = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm", {"draft_id": draft_id})
    assert confirm.status_code == 409
    err = confirm.json()["error"]
    assert err["code"] == "DRAFT_STALE"
    replacement = err["details"]["replacement_draft"]
    assert replacement["draft_id"] != draft_id
    assert replacement["total_value_aed"] == "30000.00"
    assert len(replacement["approval_stages"]) == 2  # crossed AED 25,000 threshold!
    assert world.count("purchase_requests") == before

    # Confirming the fresh replacement draft succeeds with the new price and two-stage routing.
    confirm2 = world.ravi.post(
        f"/api/assistant/conversations/{conv_id}/confirm",
        {"draft_id": replacement["draft_id"]},
    )
    assert confirm2.status_code == 200, confirm2.text
    assert confirm2.json()["purchase_request"]["total_value_aed"] == "30000.00"
    assert len(confirm2.json()["purchase_request"]["approval_stages"]) == 2


def test_vendor_deactivated_after_preview_rejected_on_confirmation(world) -> None:
    before = world.count("purchase_requests")
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    draft_id = reply["draft"]["draft_id"]

    with world.owner.begin() as c:
        c.execute(text("UPDATE vendors SET status = 'Inactive' WHERE vendor_id = 'VEND001'"))

    confirm = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm", {"draft_id": draft_id})
    assert confirm.status_code == 409
    assert confirm.json()["error"]["code"] == "VENDOR_INACTIVE"
    assert world.count("purchase_requests") == before


def test_duplicate_created_before_confirmation_rejected(world) -> None:
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    draft_id = reply["draft"]["draft_id"]

    # Same user submits identical PR through web form before confirming draft.
    web_pr = world.ravi.request("RM002", "VEND001", "1500")
    assert web_pr.status_code == 200
    after_web = world.count("purchase_requests")

    confirm = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm", {"draft_id": draft_id})
    assert confirm.status_code == 409
    assert confirm.json()["error"]["code"] == "DUPLICATE_SUSPECTED"
    assert world.count("purchase_requests") == after_web


def test_lost_graph_checkpoint_fails_safely(world) -> None:
    before = world.count("purchase_requests")
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    draft_id = reply["draft"]["draft_id"]

    # Simulate InMemorySaver checkpoint loss (e.g. API restart).
    store = get_assistant_store()
    rec = store._conversations[conv_id]  # noqa: SLF001
    store.drop_checkpoint(rec.thread_id)

    confirm = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm", {"draft_id": draft_id})
    assert confirm.status_code == 409
    assert confirm.json()["error"]["code"] == "CONVERSATION_STATE_LOST"
    assert world.count("purchase_requests") == before


def test_concurrent_confirmations_create_at_most_one_pr(world) -> None:
    before = world.count("purchase_requests")
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    draft_id = reply["draft"]["draft_id"]

    def _confirm() -> tuple[int, str | None]:
        r = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm", {"draft_id": draft_id})
        pr = r.json().get("purchase_request", {}).get("pr_id") if r.status_code == 200 else None
        return r.status_code, pr

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: _confirm(), range(3)))

    assert all(code == 200 for code, _ in results)
    pr_ids = {pr_id for _, pr_id in results}
    assert len(pr_ids) == 1
    assert world.count("purchase_requests") == before + 1


def test_committed_submission_survives_post_commit_failure_on_retry(world, monkeypatch) -> None:
    before = world.count("purchase_requests")
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    draft_id = reply["draft"]["draft_id"]

    real_submit = purchasing.submit
    called = {"n": 0}

    def _submit_then_fail_response(*args, **kwargs):  # type: ignore[no-untyped-def]
        res = real_submit(*args, **kwargs)
        called["n"] += 1
        if called["n"] == 1:
            raise RuntimeError("Simulated response generation failure after DB commit")
        return res

    monkeypatch.setattr(purchasing, "submit", _submit_then_fail_response)
    failed = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm", {"draft_id": draft_id})
    assert failed.status_code == 500

    # The DB commit survived!
    assert world.count("purchase_requests") == before + 1

    # Retrying confirm with same draft_id replays idempotently from PostgreSQL without creating a 2nd PR!
    retry = world.ravi.post(f"/api/assistant/conversations/{conv_id}/confirm", {"draft_id": draft_id})
    assert retry.status_code == 200, retry.text
    assert world.count("purchase_requests") == before + 1


# ---- Conversation & privilege isolation ---------------------------------------------------


def test_cross_user_conversation_and_draft_isolation(world) -> None:
    conv_id, reply = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    draft_id = reply["draft"]["draft_id"]

    for intruder in (world.nadia, world.karan, world.laila, world.imran):
        assert intruder.get(f"/api/assistant/conversations/{conv_id}").status_code == 404
        assert intruder.post(
            f"/api/assistant/conversations/{conv_id}/messages", {"message": "hello"}
        ).status_code == 404
        confirm_status = intruder.post(
            f"/api/assistant/conversations/{conv_id}/confirm", {"draft_id": draft_id}
        ).status_code
        assert confirm_status in (403, 404)
        assert intruder.post(
            f"/api/assistant/conversations/{conv_id}/cancel", {"draft_id": draft_id}
        ).status_code == 404

    assert world.count("audit_events", "action='authz.resource_out_of_scope'") >= 4


def test_role_downgrade_redacts_restricted_history_and_blocks_draft_confirm(world) -> None:
    # 1. Finance user (Laila) retrieves receivables in a conversation.
    rec_model = ScriptedChatModel([
        AIMessage(
            content="",
            tool_calls=[{"id": "c1", "name": "get_outstanding_receivables", "args": {}}],
        ),
        AIMessage(content="Total outstanding receivables are AED 15,390.00 (AED 10,350.00 overdue)."),
    ])
    conv_id, reply = _stage_draft_via_api(world, world.laila, rec_model, "Show outstanding payments")
    assert "15,390" in reply["content"]

    # Downgrade Laila from FINANCE to EMPLOYEE in PostgreSQL.
    with world.owner.begin() as c:
        c.execute(text("UPDATE employees SET app_role = 'EMPLOYEE' WHERE employee_id = 'EMP004'"))

    # Reloading the same conversation must REDACT the restricted receivables message!
    reloaded = world.laila.get(f"/api/assistant/conversations/{conv_id}")
    assert reloaded.status_code == 200
    body_text = reloaded.text
    assert "15,390" not in body_text and "15390" not in body_text and "10,350" not in body_text
    assert REDACTED_MESSAGE in body_text

    # 2. Ravi stages a draft, then is changed to ADMIN (loses pr:create) -> confirm denied 403!
    conv2, reply2 = _stage_draft_via_api(world, world.ravi, _draft_call_model())
    draft_id = reply2["draft"]["draft_id"]
    with world.owner.begin() as c:
        c.execute(text("UPDATE employees SET app_role = 'ADMIN' WHERE employee_id = 'EMP001'"))

    denied = world.ravi.post(f"/api/assistant/conversations/{conv2}/confirm", {"draft_id": draft_id})
    assert denied.status_code == 403


def test_expired_session_rejected_on_assistant_endpoints(world) -> None:
    conv = world.ravi.post("/api/assistant/conversations", {})
    assert conv.status_code == 200
    conv_id = conv.json()["conversation_id"]

    # Advance clock past 8h absolute session TTL.
    world.client.app.dependency_overrides[get_clock] = lambda: FixedClock(
        FIXED_NOW + timedelta(hours=10)
    )
    assert world.ravi.get(f"/api/assistant/conversations/{conv_id}").status_code == 401
    assert world.ravi.post(
        f"/api/assistant/conversations/{conv_id}/messages", {"message": "hello"}
    ).status_code == 401
