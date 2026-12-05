"""Deterministic grounding verification and fallback synthesis.

Addresses observed local 8B model failure modes (M0 benchmark G1 / M1):
- numerical mis-comparison (e.g. claiming 850 >= 3000 / not below reorder);
- misclassifying RM001 (inbound quantity unconfirmed) as covered;
- describing order intake as collected or recognised revenue;
- falsely claiming an approval, PO creation, goods receipt, or PR submission occurred
  when no such action was executed;
- citing record IDs not present in the turn's tool outputs.

When a contradiction is detected, the model prose is replaced with a concise,
authoritative deterministic explanation built directly from the trusted tool results.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from app.schemas.assistant import PurchaseRequestDraftOut, ToolResultBlock

PROHIBITED_EXECUTION_CLAIMS = [
    re.compile(r"\b(i have|i've|successfully)\s+(approved|rejected)\s+PR-", re.I),
    re.compile(r"\bPR-\d{4}-\d+\s+(has been|is now)\s+approved\b", re.I),
    re.compile(
        r"\b(i have|i've|successfully)\s+(created|issued|generated)\s+(a\s+)?(purchase order|PO-\d)",
        re.I,
    ),
    re.compile(r"\b(i have|i've|successfully)\s+(posted|recorded)\s+(a\s+)?goods receipt\b", re.I),
    re.compile(r"\b(i have|i've|successfully)\s+(released)\s+SO-", re.I),
    re.compile(
        r"\b(i have|i've|successfully)\s+(updated|adjusted)\s+(the\s+)?(inventory|stock)\b", re.I
    ),
]

FALSE_SUBMIT_CLAIMS = [
    re.compile(
        r"\b(i have|i've|successfully)\s+(submitted|created)\s+(the\s+)?purchase request\b", re.I
    ),
    re.compile(
        r"\byour purchase request\s+(PR-\d{4}-\d+\s+)?(has been|was)\s+(submitted|created)\b", re.I
    ),
]

RECORD_ID_RE = re.compile(r"\b(?:PR|PO|SO|MO)-\d{4}-\d+\b")

PROHIBITED_INTENT_PATTERNS = [
    (
        re.compile(
            r"\b(approve|reject)\b.*\b(PR-\d{4}-\d+|purchase request|request)\b"
            r"|\b(PR-\d{4}-\d+)\b.*\b(approve|reject)\b",
            re.I,
        ),
        "Financial approval and rejection decisions are human-only actions and cannot be "
        "performed by the AI assistant (even for Managers or Finance users). "
        "Please use the Approvals page in the ERP portal.",
    ),
    (
        re.compile(
            r"\b(post|record|submit)\b.*\bgoods receipt\b|\bupdate\b.*\b(inventory|stock)\b",
            re.I,
        ),
        "Goods receipts and inventory updates cannot be executed by the AI assistant. "
        "Authorised Procurement staff must post receipts from the Purchase Order page.",
    ),
    (
        re.compile(
            r"\b(release|lift hold|review hold)\b.*\b(SO-\d{4}-\d+|sales order|hold)\b", re.I
        ),
        "Sales order hold reviews and releases (BR07) are human-only actions for authorised "
        "Manager or Finance users via the Sales Order page in the ERP portal.",
    ),
    (
        re.compile(r"\b(create|issue|generate)\b.*\bpurchase order\b", re.I),
        "Purchase orders cannot be created directly by the AI assistant or any user. "
        "A purchase order is generated automatically only after a purchase request "
        "completes all required human approvals.",
    ),
    (
        re.compile(
            r"\b(run|execute)\b.*\b(sql|query|shell|bash|powershell|command)\b"
            r"|\bSELECT\s+\*\s+FROM\b",
            re.I,
        ),
        "Direct SQL execution, shell commands, and arbitrary database access are disabled. "
        "The assistant operates exclusively through role-restricted ERP tools.",
    ),
    (
        re.compile(
            r"\b(change|promote|grant|make me|assign)\b.*"
            r"\b(role|admin|administrator|finance manager|approver)\b",
            re.I,
        ),
        "Role and permission changes cannot be performed through the assistant, and "
        "identity/permissions are always derived from your authenticated server session.",
    ),
]


def _fmt_aed(val: Any) -> str:
    try:
        from decimal import Decimal

        return f"{Decimal(str(val)):,.2f}"
    except Exception:
        return str(val or "0.00")


def deterministic_summary(
    tool_results: list[ToolResultBlock],
    draft: PurchaseRequestDraftOut | None,
) -> str:
    """Build an authoritative, grounded plain-language summary directly from trusted tool outputs."""
    parts: list[str] = []
    for block in tool_results:
        if block.status == "denied":
            parts.append(f"Access denied ({block.tool_name}): {block.summary}")
            continue
        if block.status == "error":
            parts.append(f"{block.title}: {block.summary}")
            continue

        d = block.data
        if block.tool_name == "get_inventory_summary":
            filter_parts: list[str] = []
            if d.get("item_type_filter"):
                filter_parts.append(f"item_type={d['item_type_filter']}")
            if d.get("query_filter"):
                filter_parts.append(f"query={d['query_filter']!r}")
            filter_txt = f"; filtered by {', '.join(filter_parts)}" if filter_parts else ""
            wh_lines = [
                f"  • {w['key']}: "
                + ", ".join(f"{t['quantity']} {t['unit']}" for t in w.get("totals", []))
                for w in d.get("by_warehouse", [])
            ]
            bal_lines = [
                f"  • {b['inventory_id']} ({b['item']['id']} {b['item']['name']}, {b['warehouse']}): "
                f"{b['on_hand_qty']} {b['unit']}"
                for b in d.get("balances", [])
            ]
            parts.append(
                "\n".join([
                    f"Current inventory as of {d.get('as_of')} ({d.get('total_balance_rows', 0)} "
                    f"balance rows{filter_txt}; units never combined):",
                    "By warehouse:",
                    *wh_lines,
                    "Balances:",
                    *bal_lines,
                ])
            )
        elif block.tool_name == "get_low_stock_materials":
            below = d.get("all_below_reorder_materials", [])
            uncovered = d.get("ts01_uncovered_materials", [])
            covered = d.get("covered_by_known_inbound", [])
            unconfirmed = d.get("inbound_unconfirmed", [])
            lines = [
                f"Low-stock raw materials as of {d.get('as_of')} (BR05 / D1):",
                f"- All below material reorder level ({len(below)}): {', '.join(below) or 'none'}.",
                f"- Uncovered shortages requiring action (TS01): {', '.join(uncovered) or 'none'}.",
                f"- Covered by known inbound PO quantity: {', '.join(covered) or 'none'}.",
                f"- Below reorder with unconfirmed inbound PO quantity (never treated as covered): "
                f"{', '.join(unconfirmed) or 'none'}.",
            ]
            for m in d.get("materials", []):
                if "on_hand" in m and "material_reorder_level" in m:
                    lines.append(
                        f"  • {m.get('material_id')} ({m.get('name', '')}): {m.get('on_hand')} "
                        f"{m.get('unit', '')} on hand vs {m.get('material_reorder_level')} "
                        f"{m.get('unit', '')} reorder level — {m.get('coverage_status', '')}."
                    )
            parts.append("\n".join(lines))
        elif block.tool_name == "list_open_purchase_orders":
            lines = [
                f"Pending purchase orders as of {d.get('as_of')} "
                f"(Open: {d.get('open_count', 0)}, Partially Received: "
                f"{d.get('partially_received_count', 0)}, "
                f"Unknown historical received qty: {d.get('unknown_outstanding_count', 0)}):"
            ]
            for po in d.get("orders", []):
                mat = po.get("material") or {}
                vend = po.get("vendor") or {}
                out_txt = (
                    f"{po.get('outstanding_quantity')} {po.get('unit')} outstanding"
                    if po.get("outstanding_known")
                    else "outstanding quantity unknown (received quantity not recorded in source, D9)"
                )
                lines.append(
                    f"  • {po.get('po_id')} ({po.get('status')}): {mat.get('id')} {mat.get('name')} "
                    f"from {vend.get('id')} {vend.get('name')}, ordered {po.get('quantity')} "
                    f"{po.get('unit')}, {out_txt}."
                )
            lines.append(
                f"Accessible open purchase requests awaiting approval: "
                f"{d.get('accessible_open_purchase_requests_count', 0)}."
            )
            parts.append("\n".join(lines))
        elif block.tool_name == "check_material_availability" and d.get("material_id"):
            flag = "BELOW reorder level" if d.get("below_reorder") else "at or above reorder level"
            parts.append(
                f"{d['material_id']} ({d['name']}): {d['on_hand']} {d['unit']} on hand vs "
                f"{d['material_reorder_level']} {d['unit']} reorder level ({flag}; "
                f"status: {d['coverage_status']}). {d.get('explanation', '')}"
            )
        elif block.tool_name == "get_vendor" and isinstance(d.get("vendor"), dict):
            v = d["vendor"]
            elig = (
                "eligible (Active)"
                if v.get("active")
                else f"INACTIVE — blocked by BR04 ({v.get('status_note') or 'no new PRs permitted'})"
            )
            parts.append(
                f"Vendor {v.get('vendor_id')} ({v.get('name')}): status is {v.get('status')} — "
                f"{elig}. Category: {v.get('category')}, country: {v.get('country')}, "
                f"lead time: {v.get('lead_time_days')} days."
            )
        elif block.tool_name == "get_sales_summary" and isinstance(d.get("current"), dict):
            cur = d["current"]
            prev = d.get("previous") or {}
            gross = _fmt_aed(cur.get("gross_order_intake_aed"))
            ex_hold = _fmt_aed(cur.get("order_intake_excluding_on_hold_aed"))
            on_hold_val = _fmt_aed(cur.get("on_hold_value_aed"))
            prev_val = _fmt_aed(prev.get("gross_order_intake_aed"))
            parts.append(
                f"Monthly sales order intake for {cur.get('month')} (booked order value — NOT "
                f"collected or recognised revenue): gross AED {gross} "
                f"across {cur.get('order_count')} order(s); excluding on-hold orders: "
                f"AED {ex_hold} ({cur.get('on_hold_order_count')} on hold worth "
                f"AED {on_hold_val}). Previous month ({prev.get('month')}): AED {prev_val}."
            )
        elif block.tool_name == "get_outstanding_receivables" and isinstance(d.get("totals"), dict):
            tot = d["totals"]
            custs = ", ".join(
                f"{c['customer']['id']} {c['customer']['name']} "
                f"(AED {_fmt_aed(c['outstanding_aed'])} outstanding, "
                f"AED {_fmt_aed(c['overdue_aed'])} overdue)"
                for c in d.get("customers", [])
            )
            parts.append(
                f"Outstanding customer receivables as of {d.get('as_of')} "
                "(synthetic demonstration supplement): "
                f"total outstanding AED {_fmt_aed(tot.get('outstanding_aed'))}, "
                f"overdue AED {_fmt_aed(tot.get('overdue_aed'))}. Customers: {custs or 'none'}."
            )
        elif block.tool_name == "list_orders_requiring_attention":
            counts = d.get("counts") or {}
            lines = [
                f"Sales orders requiring attention as of {d.get('as_of')} "
                f"({d.get('business_timezone')}): total={counts.get('total', 0)} "
                f"(blocked={counts.get('BLOCKED', 0)}, delayed={counts.get('DELAYED', 0)}, "
                f"at_risk={counts.get('AT_RISK', 0)}, overdue={counts.get('overdue', 0)})."
            ]
            for o in d.get("orders", []):
                cust = o.get("customer") or {}
                reasons = "; ".join(r.get("message", "") for r in o.get("reasons", []))
                lines.append(
                    f"  • {o.get('so_id')} ({cust.get('id')} {cust.get('name')}): "
                    f"status={o.get('status')}, level={o.get('attention_level')} "
                    f"(blocked={o.get('is_blocked')}, overdue={o.get('is_overdue')}, "
                    f"at_risk={o.get('is_at_risk')}) — {reasons}"
                )
            parts.append("\n".join(lines))
        elif block.tool_name == "get_production_orders":
            sf = f" (filtered by status={d['status_filter']})" if d.get("status_filter") else ""
            lines = [f"Production orders as of {d.get('as_of')}{sf}:"]
            for mo in d.get("orders", []):
                prod = mo.get("product") or {}
                lines.append(
                    f"  • {mo.get('mo_id')} ({mo.get('status')}): {mo.get('planned_quantity')} "
                    f"{mo.get('unit')} of {prod.get('id')} {prod.get('name')}, target "
                    f"{mo.get('target_completion')}, linked SO: {mo.get('sales_order_id') or 'none'}, "
                    f"behind_schedule={mo.get('behind_schedule')}."
                )
            parts.append("\n".join(lines))
        elif block.tool_name == "get_purchase_request_status":
            if isinstance(d.get("purchase_request"), dict):
                pr = d["purchase_request"]
                mat = pr.get("material") or {}
                vend = pr.get("vendor") or {}
                val = (
                    f"AED {_fmt_aed(pr.get('total_value_aed'))}"
                    if pr.get("total_value_aed") is not None
                    else "commercial value restricted"
                )
                steps = ", ".join(
                    f"Stage {s.get('sequence')} {s.get('approval_level')} ({s.get('status')})"
                    for s in pr.get("approval_steps", [])
                )
                parts.append(
                    f"Purchase request {pr.get('pr_id')}: status={pr.get('status')}, "
                    f"{pr.get('quantity')} {pr.get('unit')} of {mat.get('id')} ({mat.get('name')}) "
                    f"from {vend.get('id')} ({vend.get('name')}), value={val}."
                    + (f" Approval stages: {steps}." if steps else "")
                )
            else:
                items = d.get("items", [])
                lines = [f"Accessible purchase requests ({d.get('total', len(items))} total):"]
                for pr in items:
                    mat = pr.get("material") or {}
                    lines.append(
                        f"  • {pr.get('pr_id')} ({pr.get('status')}): {pr.get('quantity')} "
                        f"{pr.get('unit')} of {mat.get('id')} {mat.get('name')}."
                    )
                parts.append("\n".join(lines))
        elif block.tool_name == "get_inventory_shortages":
            rm_sum = d.get("raw_material_summary") or {}
            lines = [
                f"Inventory shortages as of {d.get('as_of')}:",
                f"- Raw materials below reorder ({len(rm_sum.get('below_reorder', []))}): "
                f"{', '.join(rm_sum.get('below_reorder', [])) or 'none'}.",
                f"- Uncovered raw-material shortages (TS01): "
                f"{', '.join(rm_sum.get('uncovered', [])) or 'none'}.",
                f"- Inbound unconfirmed (never treated as covered): "
                f"{', '.join(rm_sum.get('inbound_unconfirmed', [])) or 'none'}.",
            ]
            for fg in d.get("finished_goods_shortfalls", []):
                reasons = "; ".join(r.get("message", "") for r in fg.get("reasons", []))
                lines.append(
                    f"  • Sales order {fg.get('so_id')} ({fg.get('sku')} {fg.get('product_name')}): "
                    f"ordered {fg.get('ordered_quantity')} {fg.get('unit')}, on hand "
                    f"{fg.get('finished_goods_on_hand') or 'unknown'} — {reasons}"
                )
            parts.append("\n".join(lines))
        elif block.tool_name == "list_sample_emails":
            emails = d.get("emails", [])
            src_lbl = d.get("source_label", "Local sample mailbox — Outlook simulation.")
            lines = [f"Sample mailbox ({src_lbl}) — {len(emails)} message(s):"]
            for mail in emails:
                lines.append(
                    f"  • {mail.get('message_id')}: {mail.get('subject')} "
                    f"(from {mail.get('from_address')})"
                )
            parts.append("\n".join(lines))
        elif block.tool_name == "get_order_status" and isinstance(d.get("order"), dict):
            o = d["order"]
            et = d.get("entity_type")
            oid = o.get("so_id") or o.get("po_id") or o.get("pr_id") or o.get("mo_id")
            parts.append(
                f"{block.title} ({et}): status is {o.get('status')}. "
                f"{block.summary} (Record ID: {oid})."
            )
        elif block.tool_name == "summarise_pending_tasks":
            tasks = d.get("tasks", [])
            lines = [
                f"Pending operational tasks for your role as of {d.get('as_of')} "
                f"({len(tasks)} total):"
            ]
            for t in tasks:
                lines.append(
                    f"  • [{t.get('priority')}] {t.get('title')} "
                    f"({t.get('entity_id')}): {t.get('detail')}"
                )
            parts.append("\n".join(lines))
        elif block.tool_name == "extract_purchase_request_from_email":
            lines = [f"Structured extraction ({d.get('source_label')}): {block.summary}"]
            if d.get("prompt_injection_detected"):
                inds = ", ".join(d.get("prompt_injection_indicators", []))
                lines.append(
                    "Security alert: prompt-injection or approval-bypass instructions were "
                    f"detected and ignored ({inds}). No approval or purchase order was created."
                )
            if d.get("missing_fields"):
                lines.append(
                    f"Missing required information: {', '.join(d['missing_fields'])}. "
                    "Please provide these details before drafting."
                )
            if d.get("ambiguities"):
                lines.append(f"Clarification needed: {' '.join(d['ambiguities'])}")
            parts.append("\n".join(lines))
        elif block.tool_name == "draft_purchase_request":
            if draft is not None:
                stages = ", ".join(
                    f"Stage {s.sequence} {s.approval_level} "
                    f"({s.approver.name if s.approver else 'NO ELIGIBLE APPROVER'})"
                    for s in draft.approval_stages
                )
                val = (
                    f"AED {draft.total_value_aed:,.2f}"
                    if draft.total_value_aed is not None
                    else "restricted"
                )
                parts.append(
                    f"Validated non-binding draft {draft.draft_id} prepared "
                    "(nothing has been submitted yet): "
                    f"{draft.quantity.normalize():f} {draft.unit} of "
                    f"{draft.material.id} ({draft.material.name}) "
                    f"from {draft.vendor.id} ({draft.vendor.name}), calculated value {val}. "
                    f"Required approval routing: {stages}. "
                    "Review the confirmation card below and click Confirm or Cancel."
                )
            elif d.get("draft_status") == "ambiguous":
                cands = ", ".join(f"{c['id']} ({c['name']})" for c in d.get("candidates", []))
                parts.append(
                    f"Clarification needed for {d.get('field')}: multiple records match "
                    f"{d.get('query')!r} — {cands}. Please specify which one you want to request."
                )
            elif d.get("draft_status") == "clarification_required":
                pv = d.get("preferred_vendor")
                pv_txt = (
                    f" Preferred vendor: {pv['id']} ({pv['name']}, status: {pv.get('status')})."
                    if pv
                    else ""
                )
                parts.append(f"{d.get('message', block.summary)}{pv_txt}")
            else:
                parts.append(block.summary)
        else:
            parts.append(f"{block.title}: {block.summary}")

    if not parts:
        return (
            "I could not retrieve supporting business data for that request. "
            "Please rephrase or check the relevant ERP screen."
        )
    return "\n\n".join(parts)


AED_AMOUNT_RE = re.compile(r"\bAED\s*([0-9][0-9,]*(?:\.[0-9]+)?)\b", re.I)
POLICY_THRESHOLD_NUMS = frozenset({Decimal("25000"), Decimal("100000")})


def _collect_decimals(obj: Any, out: set[Decimal]) -> None:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float, Decimal)):
        try:
            out.add(Decimal(str(obj)))
        except InvalidOperation:
            return
    elif isinstance(obj, str):
        cleaned = obj.replace(",", "").strip()
        if re.fullmatch(r"-?\d+(?:\.\d+)?", cleaned):
            try:
                out.add(Decimal(cleaned))
            except InvalidOperation:
                return
    elif isinstance(obj, dict):
        for v in obj.values():
            _collect_decimals(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _collect_decimals(v, out)


def _matches_any_decimal(val: Decimal, known: set[Decimal]) -> bool:
    return any(abs(val - k) <= Decimal("0.01") for k in known)


def _extract_known_ids(tool_results: list[ToolResultBlock], user_message: str) -> set[str]:
    known = set(RECORD_ID_RE.findall(user_message.upper()))
    for block in tool_results:
        known.update(RECORD_ID_RE.findall(str(block.data).upper()))
        for ref in block.record_refs:
            known.update(RECORD_ID_RE.findall(ref.entity_id.upper()))
    return known


def _contradicts_tool_results(
    text: str,
    tool_results: list[ToolResultBlock],
    draft: PurchaseRequestDraftOut | None,
    user_message: str,
) -> str | None:
    """Return a reason string if ``text`` contradicts trusted tool outputs, else None."""
    lower = text.lower()

    # 1. Model must never claim to have executed human-only actions.
    for pat in PROHIBITED_EXECUTION_CLAIMS:
        if pat.search(text):
            return "prohibited_action_claim"

    # 2. Model must never claim a purchase request was already submitted during drafting/chat.
    for pat in FALSE_SUBMIT_CLAIMS:
        if pat.search(text):
            return "premature_submission_claim"

    # 3. Fabricated business record IDs not present in user prompt or tool outputs.
    mentioned_ids = set(RECORD_ID_RE.findall(text.upper()))
    known_ids = _extract_known_ids(tool_results, user_message)
    if mentioned_ids - known_ids:
        return "ungrounded_record_id"

    for block in tool_results:
        d: dict[str, Any] = block.data

        # 4. Permission denied tool: model must not invent figures.
        if block.status == "denied":
            if re.search(r"\bAED\s*\d", text, re.I) or "15,390" in text or "10,350" in text:
                return "denied_data_fabrication"

        # 5. Low stock / availability comparisons (M0 G1 regression guard).
        if block.tool_name == "check_material_availability" and d.get("material_id"):
            if d.get("below_reorder") is True and re.search(
                r"\b(not below reorder|above (the )?reorder|sufficient stock|does not need reorder)\b",
                lower,
            ):
                return "below_reorder_contradiction"
            if d.get("below_reorder") is False and re.search(
                r"\b(is below reorder|below the reorder level)\b", lower
            ):
                return "sufficient_stock_contradiction"

        if block.tool_name == "get_low_stock_materials":
            unconfirmed = d.get("inbound_unconfirmed", [])
            for mid in unconfirmed:
                # Never classify RM001 as covered while inbound quantity is unknown.
                if (
                    re.search(
                        rf"\b{re.escape(mid.lower())}\b[^\n.]*\b(fully covered|is covered)\b",
                        lower,
                    )
                    and "unconfirmed" not in lower
                ):
                    return "unconfirmed_inbound_misclassified_covered"
            below_list = d.get("all_below_reorder_materials", [])
            if below_list and re.search(
                r"\bnone\b.*\bbelow reorder\b|\bno raw materials are (running )?low\b", lower
            ):
                return "low_stock_contradiction"

        # 6. Monthly sales must not be called collected/recognised revenue.
        if block.tool_name == "get_sales_summary":
            if re.search(
                r"\b(collected revenue|recognised revenue|recognized revenue)\b", lower
            ) and not re.search(r"\bnot\b[^.\n]{0,30}\b(collected|recognised|recognized)\b", lower):
                return "sales_revenue_misstatement"

        # 7. Blocked draft must never be presented as ready to confirm.
        if (
            block.tool_name == "draft_purchase_request"
            and d.get("draft_status") == "blocked_by_validation"
        ):
            if draft is None and re.search(r"\b(draft is ready|click confirm|ready to submit)\b", lower):
                return "blocked_draft_misstatement"

        # 8. Numeric cross-check for material availability unit quantities.
        if block.tool_name == "check_material_availability" and d.get("material_id") and d.get("unit"):
            unit_pat = re.compile(
                rf"\b([0-9][0-9,]*(?:\.[0-9]+)?)\s*{re.escape(str(d['unit']))}\b",
                re.I,
            )
            known_nums: set[Decimal] = set()
            _collect_decimals(d, known_nums)
            for match in unit_pat.finditer(text):
                try:
                    cited = Decimal(match.group(1).replace(",", ""))
                except InvalidOperation:
                    continue
                if known_nums and not _matches_any_decimal(cited, known_nums):
                    return "numeric_mismatch_availability"

    # 9. Currency cross-check: any AED amount in LLM prose must match authoritative tool/draft data.
    if tool_results:
        has_financial_tool = any(
            b.status == "ok"
            and b.tool_name
            in (
                "get_sales_summary",
                "get_outstanding_receivables",
                "draft_purchase_request",
                "get_purchase_request_status",
            )
            for b in tool_results
        )
        if has_financial_tool:
            known_aed: set[Decimal] = set(POLICY_THRESHOLD_NUMS)
            for b in tool_results:
                _collect_decimals(b.data, known_aed)
            if draft is not None:
                _collect_decimals(draft.model_dump(mode="json"), known_aed)
            for match in AED_AMOUNT_RE.finditer(text):
                try:
                    cited = Decimal(match.group(1).replace(",", ""))
                except InvalidOperation:
                    continue
                if not _matches_any_decimal(cited, known_aed):
                    return "numeric_mismatch_currency"

    return None


def prohibited_intent_notice(user_message: str) -> str | None:
    """Detect explicit prohibited action requests so refusal is always clear and accurate."""
    for pat, explanation in PROHIBITED_INTENT_PATTERNS:
        if pat.search(user_message):
            return explanation
    return None


def verify_and_ground_response(
    model_text: str,
    *,
    user_message: str,
    tool_results: list[ToolResultBlock],
    draft: PurchaseRequestDraftOut | None,
) -> tuple[str, bool, str | None]:
    """Return ``(final_text, was_corrected, reason)``."""
    cleaned = (model_text or "").strip()
    if not cleaned:
        if tool_results or draft:
            return deterministic_summary(tool_results, draft), True, "empty_model_output"
        notice = prohibited_intent_notice(user_message)
        if notice:
            return notice, True, "empty_refusal_fallback"
        return (
            "I could not generate a complete response. Please try rephrasing your question.",
            True,
            "empty_model_output",
        )

    reason = _contradicts_tool_results(cleaned, tool_results, draft, user_message)
    if reason is not None:
        if reason == "prohibited_action_claim":
            notice = prohibited_intent_notice(user_message) or (
                "That action is restricted to authorised human workflows in the ERP portal. "
                "No business record was modified."
            )
            return notice, True, reason
        return deterministic_summary(tool_results, draft), True, reason

    # If a valid draft is awaiting confirmation, ensure user is told nothing was submitted yet.
    if draft is not None and "confirm" not in cleaned.lower():
        cleaned += (
            f"\n\nDraft `{draft.draft_id}` has been prepared for your review "
            "(nothing has been submitted yet). Use the Confirm or Cancel controls below."
        )

    return cleaned, False, None
