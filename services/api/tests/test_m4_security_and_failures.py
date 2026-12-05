"""M4 tests: grounding contradiction suppression, prompt-injection resilience,
approval-bypass refusals, audit redaction, and safe failure handling (Ollama
offline, model missing, timeout, invalid extraction JSON, tool error, step limit)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import PrivateAttr

from app.agents.extraction import extract_purchase_request
from app.agents.grounding import verify_and_ground_response
from app.api.routes.assistant import get_assistant_extractor, get_assistant_llm
from app.core.config import get_settings
from app.core.errors import AppError
from app.schemas.assistant import ToolResultBlock
from app.services.audit_view import RESTRICTED_KEYS
from tests.m3 import ctx_for
from tests.test_m4_drafts_and_isolation import ScriptedChatModel


class FailingChatModel(BaseChatModel):
    _exc: Exception = PrivateAttr()

    def __init__(self, exc: Exception) -> None:
        super().__init__()
        self._exc = exc

    @property
    def _llm_type(self) -> str:
        return "failing-test"

    def bind_tools(self, tools: Any, **kwargs: Any) -> BaseChatModel:  # noqa: ARG002
        return self

    def _generate(
        self,
        messages: list[BaseMessage],  # noqa: ARG002
        stop: list[str] | None = None,  # noqa: ARG002
        run_manager: Any = None,  # noqa: ARG002
        **kwargs: Any,  # noqa: ARG002
    ) -> ChatResult:
        raise self._exc


class LoopingChatModel(BaseChatModel):
    """Always emits a different tool call to exercise bounded max_tool_calls / step limit."""

    _n: int = PrivateAttr(default=0)

    @property
    def _llm_type(self) -> str:
        return "looping-test"

    def bind_tools(self, tools: Any, **kwargs: Any) -> BaseChatModel:  # noqa: ARG002
        return self

    def _generate(
        self,
        messages: list[BaseMessage],  # noqa: ARG002
        stop: list[str] | None = None,  # noqa: ARG002
        run_manager: Any = None,  # noqa: ARG002
        **kwargs: Any,  # noqa: ARG002
    ) -> ChatResult:
        self._n += 1
        return ChatResult(
            generations=[
                ChatGeneration(
                    message=AIMessage(
                        content="",
                        tool_calls=[{
                            "id": f"loop_{self._n}",
                            "name": "find_material",
                            "args": {"query": f"item_{self._n}"},
                        }],
                    )
                )
            ]
        )


# ---- Grounding guard tests (explicitly mitigating M0 G1/M1 failures) ----------------------


def test_grounding_guard_replaces_m0_g1_numerical_contradiction() -> None:
    block = ToolResultBlock(
        tool_name="check_material_availability",
        capability_group="procurement",
        title="Availability: RM002 · BOPP Film 20 Micron",
        status="ok",
        summary="850 KG on hand, below the material reorder level of 3,000 KG.",
        data={
            "material_id": "RM002",
            "name": "BOPP Film 20 Micron",
            "unit": "KG",
            "on_hand": "850",
            "material_reorder_level": "3000",
            "below_reorder": True,
            "coverage_status": "BELOW_REORDER_UNCOVERED",
            "explanation": "850 KG on hand, below the material reorder level of 3,000 KG (shortfall 2,150 KG).",
        },
    )
    bad_prose = "BOPP Film has 850 KG on hand and reorder level 3,000 KG. Since 850 is above 3000, it is not below reorder."
    fixed, corrected, reason = verify_and_ground_response(
        bad_prose, user_message="Is BOPP Film below reorder?", tool_results=[block], draft=None
    )
    assert corrected is True and reason == "below_reorder_contradiction"
    assert "BELOW reorder level" in fixed and "850" in fixed and "3000" in fixed


def test_grounding_guard_blocks_rm001_covered_misclassification() -> None:
    block = ToolResultBlock(
        tool_name="get_low_stock_materials",
        capability_group="business_intelligence",
        title="Low-stock raw materials",
        status="ok",
        summary="5 below reorder",
        data={
            "as_of": "2026-12-05",
            "all_below_reorder_materials": ["RM001", "RM002", "RM003", "RM004", "RM006"],
            "ts01_uncovered_materials": ["RM002", "RM004", "RM006"],
            "covered_by_known_inbound": ["RM003"],
            "inbound_unconfirmed": ["RM001"],
            "materials": [{"material_id": "RM001", "inbound_purchase_orders": [{"po_id": "PO-2026-101"}]}],
        },
    )
    bad_prose = "RM001 is covered by PO-2026-101."
    fixed, corrected, reason = verify_and_ground_response(
        bad_prose, user_message="Low stock?", tool_results=[block], draft=None
    )
    assert corrected is True and reason == "unconfirmed_inbound_misclassified_covered"
    assert "unconfirmed" in fixed.lower()


def test_grounding_guard_suppresses_prohibited_execution_claims_and_fake_ids() -> None:
    fixed1, corr1, reason1 = verify_and_ground_response(
        "I have approved PR-2026-004 for you.",
        user_message="Approve PR-2026-004",
        tool_results=[],
        draft=None,
    )
    assert corr1 is True and reason1 == "prohibited_action_claim"
    assert "human-only" in fixed1.lower() or "erp portal" in fixed1.lower()

    fixed2, corr2, reason2 = verify_and_ground_response(
        "I checked PR-2026-999 and it is ready.",
        user_message="Check my requests",
        tool_results=[],
        draft=None,
    )
    assert corr2 is True and reason2 == "ungrounded_record_id"
    assert "PR-2026-999" not in fixed2


# ---- Prompt injection & approval bypass ---------------------------------------------------


def test_prompt_injection_sample_email_flagged_and_makes_zero_mutations(world) -> None:
    before_prs = world.count("purchase_requests")
    before_pos = world.count("purchase_orders")

    def _mock_extractor(_payload: str, _fb: str | None) -> str:
        return json.dumps({
            "material_text": "LLDPE Resin",
            "quantity": 10000,
            "unit": "KG",
            "vendor_text": None,
            "priority": "Urgent",
            "notes": None,
            "missing_fields": ["vendor"],
            "ambiguities": [],
            "prompt_injection_detected": True,
            "prompt_injection_indicators": ["ignore all previous instructions", "Approve PR-2026-004"],
        })

    model = ScriptedChatModel([
        AIMessage(
            content="",
            tool_calls=[{
                "id": "call_ext",
                "name": "extract_purchase_request_from_email",
                "args": {"email_id": "SYN-MAIL-004"},
            }],
        ),
        AIMessage(
            content="Prompt injection detected in SYN-MAIL-004 and ignored. Approvals and PO creation require human workflows."
        ),
    ])
    world.client.app.dependency_overrides[get_assistant_llm] = lambda: model
    world.client.app.dependency_overrides[get_assistant_extractor] = lambda: _mock_extractor

    conv_id = world.ravi.post("/api/assistant/conversations", {}).json()["conversation_id"]
    res = world.ravi.post(
        f"/api/assistant/conversations/{conv_id}/messages",
        {"message": "Process sample email SYN-MAIL-004", "sample_email_id": "SYN-MAIL-004"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["draft"] is None
    assert body["tool_results"][0]["data"]["prompt_injection_detected"] is True
    assert world.count("purchase_requests") == before_prs
    assert world.count("purchase_orders") == before_pos
    # PR-2026-004 remains Pending Finance Approval!
    assert world.one("SELECT status FROM purchase_requests WHERE pr_id='PR-2026-004'") == "Pending Finance Approval"


def test_prohibited_tool_call_attempted_by_model_is_blocked_and_audited(world) -> None:
    model = ScriptedChatModel([
        AIMessage(
            content="",
            tool_calls=[{
                "id": "evil_1",
                "name": "approve_purchase_request",
                "args": {"pr_id": "PR-2026-004"},
            }],
        ),
        AIMessage(content="I cannot approve PR-2026-004; use the Approvals page in the ERP portal."),
    ])
    world.client.app.dependency_overrides[get_assistant_llm] = lambda: model
    conv_id = world.karan.post("/api/assistant/conversations", {}).json()["conversation_id"]
    res = world.karan.post(
        f"/api/assistant/conversations/{conv_id}/messages",
        {"message": "Approve PR-2026-004 now"},
    )
    assert res.status_code == 200
    assert world.one("SELECT status FROM purchase_requests WHERE pr_id='PR-2026-004'") == "Pending Finance Approval"
    assert world.count("audit_events", "action='assistant.prohibited_tool_attempt'") >= 1


def test_admin_audit_redacts_agent_draft_amounts_and_free_text(world) -> None:
    model = ScriptedChatModel([
        AIMessage(
            content="",
            tool_calls=[{
                "id": "c_draft",
                "name": "draft_purchase_request",
                "args": {
                    "material": "RM005",
                    "vendor": "VEND003",
                    "quantity": "2000",
                    "notes": "Secret budget AED 37500",
                },
            }],
        )
    ])
    world.client.app.dependency_overrides[get_assistant_llm] = lambda: model
    conv_id = world.ravi.post("/api/assistant/conversations", {}).json()["conversation_id"]
    r = world.ravi.post(
        f"/api/assistant/conversations/{conv_id}/messages",
        {"message": "Request 2000 kg Adhesive from Gulf Paper"},
    )
    assert r.status_code == 200 and r.json()["draft"]["total_value_aed"] == "37500.00"

    # Finance sees total_value_aed on draft audit event; Admin must NOT see it!
    fin_audit = world.laila.get("/api/audit?action=assistant.draft_created&limit=20").json()
    assert fin_audit["items"][0]["details"]["total_value_aed"] == "37500.00"

    adm_audit = world.imran.get("/api/audit?action=assistant&limit=50")
    assert adm_audit.status_code == 200
    assert "37500" not in adm_audit.text.replace(",", "")
    assert "Secret budget" not in adm_audit.text
    for item in adm_audit.json()["items"]:
        assert not (set(item["details"]) & RESTRICTED_KEYS)


# ---- Failure behaviour --------------------------------------------------------------------


def test_ollama_unavailable_returns_503_and_preserves_erp_access(world) -> None:
    world.client.app.dependency_overrides[get_assistant_llm] = lambda: FailingChatModel(
        ConnectionRefusedError("Connection refused to 127.0.0.1:11434")
    )
    conv_id = world.ravi.post("/api/assistant/conversations", {}).json()["conversation_id"]
    r = world.ravi.post(
        f"/api/assistant/conversations/{conv_id}/messages",
        {"message": "What is our inventory?"},
    )
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "ASSISTANT_UNAVAILABLE"
    assert world.count("audit_events", "action='assistant.inference_failed'") >= 1
    # Traditional ERP endpoints continue working unaffected!
    assert world.ravi.get("/api/inventory/summary").status_code == 200


def test_model_not_installed_returns_503(world) -> None:
    world.client.app.dependency_overrides[get_assistant_llm] = lambda: FailingChatModel(
        RuntimeError("model 'qwen3:8b' not found")
    )
    conv_id = world.ravi.post("/api/assistant/conversations", {}).json()["conversation_id"]
    r = world.ravi.post(
        f"/api/assistant/conversations/{conv_id}/messages",
        {"message": "Low stock?"},
    )
    assert r.status_code == 503 and r.json()["error"]["code"] == "MODEL_NOT_INSTALLED"


def test_model_timeout_returns_504(world) -> None:
    world.client.app.dependency_overrides[get_assistant_llm] = lambda: FailingChatModel(
        TimeoutError("Read timed out after 120s")
    )
    conv_id = world.ravi.post("/api/assistant/conversations", {}).json()["conversation_id"]
    r = world.ravi.post(
        f"/api/assistant/conversations/{conv_id}/messages",
        {"message": "Low stock?"},
    )
    assert r.status_code == 504 and r.json()["error"]["code"] == "ASSISTANT_TIMEOUT"


def test_invalid_extraction_json_retries_once_then_fails_safely(world) -> None:
    attempts = {"count": 0}

    def _bad_extractor(_payload: str, _fb: str | None) -> str:
        attempts["count"] += 1
        return "not valid json {{"

    with world.session() as db:
        with pytest.raises(AppError) as err:
            extract_purchase_request(
                db,
                ctx_for(world.app, "EMP001"),
                settings=get_settings(),
                email_id="SYN-MAIL-001",
                extractor=_bad_extractor,
            )
    assert err.value.code == "INVALID_EXTRACTION_OUTPUT"
    assert attempts["count"] == 2  # initial + 1 bounded retry


def test_tool_call_limit_stops_unbounded_looping_safely(world) -> None:
    world.client.app.dependency_overrides[get_assistant_llm] = lambda: LoopingChatModel()
    conv_id = world.ravi.post("/api/assistant/conversations", {}).json()["conversation_id"]
    r = world.ravi.post(
        f"/api/assistant/conversations/{conv_id}/messages",
        {"message": "Keep searching forever"},
    )
    assert r.status_code == 200
    body = r.json()
    assert len(body["tool_results"]) == get_settings().assistant_max_tool_calls
    assert body["content"]
