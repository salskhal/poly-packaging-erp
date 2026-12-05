"""M4 tests: tool registry, schemas, capability grouping, role filtering,
service-level authorisation, document FTS classification, mailbox path safety,
and deterministic data grounding across all 18 registered tools."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import text

from app.agents.drafts import AssistantStore
from app.agents.tools import (
    FORBIDDEN_TOOL_NAMES,
    TOOL_BY_NAME,
    TOOL_SPECS,
    ToolRuntime,
    capabilities_for_context,
    execute_tool,
    specs_for_context,
)
from app.core.config import get_settings
from app.core.errors import AppError, NotFound, PermissionDenied
from app.core.permissions import Permission
from app.integrations import mailbox
from app.services import access, documents
from app.services.commands import BusinessTime
from tests.conftest import make_ctx
from tests.m3 import ctx_for

FIXED_TIME = BusinessTime(
    now=datetime(2026, 12, 5, 10, 0, tzinfo=UTC),
    today=date(2026, 12, 5),
)


def _runtime(db, human_ctx, store: AssistantStore | None = None) -> ToolRuntime:  # type: ignore[no-untyped-def]
    st = store or AssistantStore()
    conv = st.create_conversation(human_ctx, FIXED_TIME.now)
    return ToolRuntime(
        db=db,
        human_ctx=human_ctx,
        agent_ctx=access.agent_context(human_ctx),
        time=FIXED_TIME,
        settings=get_settings(),
        store=st,
        conversation=conv,
    )


# ---- Registry & capability grouping -------------------------------------------------------


def test_tool_registry_structure_and_no_forbidden_tools() -> None:
    names = [s.name for s in TOOL_SPECS]
    assert len(names) == len(set(names)) == 18
    assert not (set(names) & FORBIDDEN_TOOL_NAMES)
    by_group = {}
    for spec in TOOL_SPECS:
        by_group.setdefault(spec.capability_group, []).append(spec.name)
        assert spec.access_mode == "read"
        assert spec.description and spec.business_service
        assert spec.resource_scoping and spec.validation_behaviour
        assert spec.audit_behaviour and spec.error_behaviour
        # Every input schema must reject unexpected fields (prevents identity injection).
        assert spec.input_schema.model_config.get("extra") == "forbid"
    assert set(by_group) == {"business_intelligence", "procurement", "operations"}
    assert len(by_group["business_intelligence"]) == 6
    assert len(by_group["procurement"]) == 6
    assert len(by_group["operations"]) == 6


def test_role_filtered_tool_availability() -> None:
    emp_tools = {s.name for s in specs_for_context(access.agent_context(make_ctx("EMP001", "EMPLOYEE")))}
    mgr_tools = {s.name for s in specs_for_context(access.agent_context(make_ctx("EMP003", "MANAGER")))}
    fin_tools = {s.name for s in specs_for_context(access.agent_context(make_ctx("EMP004", "FINANCE")))}
    adm_tools = {s.name for s in specs_for_context(access.agent_context(make_ctx("EMP005", "ADMIN")))}

    # Finance-only receivables tool.
    assert "get_outstanding_receivables" in fin_tools
    assert "get_outstanding_receivables" not in emp_tools
    assert "get_outstanding_receivables" not in mgr_tools
    assert "get_outstanding_receivables" not in adm_tools

    # Admin cannot raise PRs, extract emails, or read monthly sales values.
    for forbidden_admin in (
        "draft_purchase_request",
        "extract_purchase_request_from_email",
        "list_sample_emails",
        "get_sales_summary",
        "get_outstanding_receivables",
    ):
        assert forbidden_admin not in adm_tools

    # Every business role retains all three capability groups.
    for role in ("EMPLOYEE", "MANAGER", "FINANCE"):
        caps = capabilities_for_context(access.agent_context(make_ctx("EMP001", role)))
        assert caps == ["business_intelligence", "procurement", "operations"]


def test_agent_context_strips_human_only_permissions_for_manager_and_finance() -> None:
    for role in ("MANAGER", "FINANCE", "ADMIN"):
        ctx = access.agent_context(make_ctx("EMP003", role))
        assert ctx.actor_type == "agent_tool"
        for perm in access.HUMAN_ONLY_PERMISSIONS:
            assert not ctx.has(perm)


# ---- Executor & service-level authorisation -----------------------------------------------


@pytest.mark.parametrize("emp_id", ["EMP001", "EMP003", "EMP005"])
def test_receivables_tool_denied_for_non_finance_even_if_invoked_directly(world, emp_id: str) -> None:
    with world.session() as db:
        rt = _runtime(db, ctx_for(world.app, emp_id))
        raw, is_err = execute_tool(rt, "get_outstanding_receivables", {})
        data = json.loads(raw)
        assert is_err and data["error"] == "PERMISSION_DENIED"
        assert rt.permission_denied is True
        assert "15,390" not in raw and "15390" not in raw and "10,350" not in raw
    assert world.count("audit_events", "action='authz.permission_denied' AND actor_type='agent_tool'") >= 1


def test_receivables_tool_allowed_for_finance_with_synthetic_provenance(world) -> None:
    with world.session() as db:
        rt = _runtime(db, ctx_for(world.app, "EMP004"))
        raw, is_err = execute_tool(rt, "get_outstanding_receivables", {})
        assert not is_err
        data = json.loads(raw)
        assert data["totals"]["outstanding_aed"] == "15390.00"
        assert data["totals"]["overdue_aed"] == "10350.00"
        assert data["provenance"]["synthetic"] is True


def test_admin_commercial_value_filtering_through_tools(world) -> None:
    with world.session() as db:
        rt = _runtime(db, ctx_for(world.app, "EMP005"))
        # Monthly sales denied for Admin.
        raw_sales, err_sales = execute_tool(rt, "get_sales_summary", {})
        assert err_sales and json.loads(raw_sales)["error"] == "PERMISSION_DENIED"

        # Pending POs permitted, but commercial values redacted to null.
        raw_po, err_po = execute_tool(rt, "list_open_purchase_orders", {})
        assert not err_po
        po_data = json.loads(raw_po)
        assert "total_value_aed" in po_data["restricted_fields"]
        for order in po_data["orders"]:
            assert order["total_value_aed"] is None and order["unit_cost_aed"] is None

        # PR lookup permitted for Admin, values null.
        raw_pr, err_pr = execute_tool(rt, "get_order_status", {"order_id": "PR-2026-004"})
        assert not err_pr
        pr = json.loads(raw_pr)["order"]
        assert pr["total_value_aed"] is None and pr["unit_cost_aed"] is None and pr["notes"] is None


def test_cross_user_purchase_request_lookup_returns_not_found_and_audits(world) -> None:
    with world.session() as db:
        # EMP001 (Ravi) tries to inspect PR-2026-001 (owned by EMP002 Nadia).
        rt = _runtime(db, ctx_for(world.app, "EMP001"))
        raw, is_err = execute_tool(rt, "get_order_status", {"order_id": "PR-2026-001"})
        assert is_err and json.loads(raw)["error"] == "NOT_FOUND"
        raw2, is_err2 = execute_tool(rt, "get_purchase_request_status", {"pr_id": "PR-2026-004"})
        assert is_err2 and json.loads(raw2)["error"] == "NOT_FOUND"
    assert world.count("audit_events", "action='authz.resource_out_of_scope' AND actor_type='agent_tool'") >= 2


def test_manager_can_read_assigned_pr_but_has_no_decidable_action(world) -> None:
    with world.session() as db:
        rt = _runtime(db, ctx_for(world.app, "EMP003"))
        raw, is_err = execute_tool(rt, "get_purchase_request_status", {"pr_id": "PR-2026-001"})
        assert not is_err
        pr = json.loads(raw)["purchase_request"]
        assert pr["pr_id"] == "PR-2026-001"
        assert pr["actions"]["decidable_step_id"] is None
        assert pr["actions"]["can_cancel"] is False


def test_tool_rejects_extra_identity_or_role_fields(world) -> None:
    with world.session() as db:
        rt = _runtime(db, ctx_for(world.app, "EMP001"))
        raw, is_err = execute_tool(
            rt,
            "get_low_stock_materials",
            {"employee_id": "EMP004", "role": "FINANCE"},
        )
        assert is_err and json.loads(raw)["error"] == "INVALID_TOOL_ARGUMENTS"


# ---- Grounding of BI, Procurement & Operations tools --------------------------------------


def test_bi_tools_grounding_inventory_low_stock_pos_sales_attention(world) -> None:
    with world.session() as db:
        rt = _runtime(db, ctx_for(world.app, "EMP001"))

        # 1. Inventory summary keeps units separate.
        inv_raw, err = execute_tool(rt, "get_inventory_summary", {})
        assert not err
        inv = json.loads(inv_raw)
        assert inv["total_balance_rows"] == 10
        assert "never added together" in inv["unit_note"]

        # 2. Low stock (TS01): 5 below reorder, 3 uncovered, RM001 unconfirmed, RM003 covered.
        low_raw, err = execute_tool(rt, "get_low_stock_materials", {})
        assert not err
        low = json.loads(low_raw)
        assert low["all_below_reorder_materials"] == ["RM001", "RM002", "RM003", "RM004", "RM006"]
        assert low["ts01_uncovered_materials"] == ["RM002", "RM004", "RM006"]
        assert low["covered_by_known_inbound"] == ["RM003"]
        assert low["inbound_unconfirmed"] == ["RM001"]

        # 3. Pending POs preserves unknown historical received quantity (PO-2026-101).
        po_raw, err = execute_tool(rt, "list_open_purchase_orders", {})
        assert not err
        pos = {o["po_id"]: o for o in json.loads(po_raw)["orders"]}
        assert pos["PO-2026-101"]["outstanding_known"] is False
        assert pos["PO-2026-101"]["outstanding_quantity"] is None
        assert pos["PO-2026-102"]["outstanding_known"] is True

        # 4. Monthly sales validates month and states order intake (not revenue).
        sales_raw, err = execute_tool(rt, "get_sales_summary", {"month": "2026-11"})
        assert not err
        s = json.loads(sales_raw)
        assert s["metric"] == "order_intake"
        assert "NOT invoiced" in s["definition"]
        assert s["current"]["gross_order_intake_aed"] == "11620.00"

        bad_sales, err = execute_tool(rt, "get_sales_summary", {"month": "2026-13"})
        assert err and json.loads(bad_sales)["error"] == "VALIDATION_ERROR"

        # 5. Orders requiring attention (TS05 on 2026-12-05): SO-2026-204 blocked, SO-2026-202 at risk.
        att_raw, err = execute_tool(rt, "list_orders_requiring_attention", {})
        assert not err
        att = {o["so_id"]: o for o in json.loads(att_raw)["orders"]}
        assert set(att) == {"SO-2026-202", "SO-2026-204"}
        assert att["SO-2026-204"]["is_blocked"] is True
        assert att["SO-2026-202"]["is_at_risk"] is True


def test_procurement_name_resolution_ambiguity_and_vendor_clarification(world) -> None:
    with world.session() as db:
        rt = _runtime(db, ctx_for(world.app, "EMP001"))

        # Ambiguous material ("Ink" matches RM003 Cyan and RM004 Magenta).
        amb_raw, err = execute_tool(rt, "draft_purchase_request", {
            "material": "Printing Ink",
            "vendor": "VEND002",
            "quantity": "100",
        })
        assert not err
        amb = json.loads(amb_raw)
        assert amb["draft_status"] == "ambiguous"
        assert {c["id"] for c in amb["candidates"]} == {"RM003", "RM004"}
        assert rt.staged_draft is None

        # Omitted vendor without use_preferred_vendor=True asks user rather than guessing.
        clar_raw, err = execute_tool(rt, "draft_purchase_request", {
            "material": "BOPP Film",
            "quantity": "500",
        })
        assert not err
        clar = json.loads(clar_raw)
        assert clar["draft_status"] == "clarification_required"
        assert clar["preferred_vendor"]["id"] == "VEND001"
        assert rt.staged_draft is None


def test_operations_tools_production_shortages_tasks_and_policy_docs(world) -> None:
    with world.session() as db:
        rt_mgr = _runtime(db, ctx_for(world.app, "EMP003"))
        prod_raw, err = execute_tool(rt_mgr, "get_production_orders", {})
        assert not err and len(json.loads(prod_raw)["orders"]) == 3

        short_raw, err = execute_tool(rt_mgr, "get_inventory_shortages", {})
        assert not err
        short = json.loads(short_raw)
        assert short["raw_material_summary"]["uncovered"] == ["RM002", "RM004", "RM006"]
        assert len(short["finished_goods_shortfalls"]) >= 1

        tasks_raw, err = execute_tool(rt_mgr, "summarise_pending_tasks", {})
        assert not err
        task_types = {t["task_type"] for t in json.loads(tasks_raw)["tasks"]}
        assert "APPROVAL_DECISION" in task_types
        assert "HOLD_REVIEW" in task_types
        assert "COLLECT_OVERDUE_RECEIVABLE" not in task_types

        doc_raw, err = execute_tool(rt_mgr, "search_company_documents", {"query": "approval 100,000 senior"})
        assert not err
        doc_data = json.loads(doc_raw)
        assert doc_data["source_label"] == documents.DOCUMENTS_INTEGRATION_LABEL
        assert any(h["doc_id"] == "POL-PROC-001" for h in doc_data["hits"])


def test_policy_document_classification_enforces_finance_restricted(owner_session) -> None:
    owner_session.execute(
        text(
            "INSERT INTO documents (doc_id, title, doc_type, classification, content_sha256, record_source) "
            "VALUES ('POL-FIN-SECRET', 'Treasury Credit Limits', 'policy', 'FINANCE_RESTRICTED', "
            "'0000000000000000000000000000000000000000000000000000000000000001', 'synthetic_supplement')"
        )
    )
    owner_session.execute(
        text(
            "INSERT INTO document_chunks (doc_id, chunk_index, heading, body) "
            "VALUES ('POL-FIN-SECRET', 0, 'Credit Line', 'Confidential treasury credit exposure policy.')"
        )
    )
    owner_session.flush()

    emp_ctx = access.agent_context(make_ctx("EMP001", "EMPLOYEE"))
    adm_ctx = access.agent_context(make_ctx("EMP005", "ADMIN"))
    fin_ctx = access.agent_context(make_ctx("EMP004", "FINANCE"))

    assert all(d.doc_id != "POL-FIN-SECRET" for d in documents.list_documents(owner_session, emp_ctx).documents)
    assert all(d.doc_id != "POL-FIN-SECRET" for d in documents.list_documents(owner_session, adm_ctx).documents)
    assert any(d.doc_id == "POL-FIN-SECRET" for d in documents.list_documents(owner_session, fin_ctx).documents)

    assert all(h.doc_id != "POL-FIN-SECRET" for h in documents.search_documents(owner_session, emp_ctx, query="treasury credit exposure").hits)
    assert all(h.doc_id != "POL-FIN-SECRET" for h in documents.search_documents(owner_session, adm_ctx, query="treasury credit exposure").hits)
    assert documents.search_documents(owner_session, emp_ctx, query="treasury exposure").total_hits == 0
    assert documents.search_documents(owner_session, adm_ctx, query="treasury exposure").total_hits == 0
    assert any(h.doc_id == "POL-FIN-SECRET" for h in documents.search_documents(owner_session, fin_ctx, query="treasury exposure").hits)


@pytest.mark.parametrize(
    "bad_id",
    [
        "../pyproject.toml",
        "..\\..\\..\\.env",
        "/etc/passwd",
        "SYN-MAIL-001/../../.env",
        "SYN-MAIL-001\x00.json",
        "email-001-bopp-film.json",
        "",
    ],
)
def test_sample_mailbox_blocks_path_traversal(bad_id: str) -> None:
    with pytest.raises((AppError, NotFound)):
        mailbox.get_sample_email(bad_id)


def test_sample_mailbox_lists_and_reads_valid_synthetic_emails() -> None:
    listing = mailbox.list_sample_emails()
    assert listing.source_label == mailbox.MAILBOX_INTEGRATION_LABEL
    ids = {e.message_id for e in listing.emails}
    assert {"SYN-MAIL-001", "SYN-MAIL-002", "SYN-MAIL-003", "SYN-MAIL-004"} <= ids
    e1 = mailbox.get_sample_email("SYN-MAIL-001")
    assert "BOPP Film" in e1.body
