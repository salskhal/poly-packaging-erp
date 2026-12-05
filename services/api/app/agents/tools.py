"""Explicit registry of typed, role-filtered ERP agent tools and controlled executor.

Every tool:
- declares its capability group, Pydantic input/output schemas, permissions,
  business service, scoping, validation, audit, and error behaviour;
- executes using ``access.agent_context(ctx)`` (server-derived user identity,
  ``actor_type="agent_tool"``, stripped of human-only permissions);
- delegates business rules to existing deterministic services without duplicating logic;
- never exposes SQL, shell, filesystem, HTTP, approvals, goods receipts, hold releases,
  direct PO creation, inventory updates, or admin changes.
"""

from __future__ import annotations

import json
import time as pytime
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Annotated, Any, Literal

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.orm import Session

from app.agents.drafts import AssistantStore, ConversationRecord, PendingDraft
from app.agents.extraction import (
    ExtractionResultOut,
    ExtractorCallable,
    extract_purchase_request,
    wrap_untrusted_text,
)
from app.core.config import Settings
from app.core.errors import AppError, NotFound, PermissionDenied
from app.core.permissions import Permission
from app.integrations.mailbox import MAILBOX_INTEGRATION_LABEL, list_sample_emails
from app.schemas.assistant import (
    CapabilityGroup,
    ExecutionEvent,
    PolicyRef,
    PurchaseRequestDraftOut,
    RecordRef,
    ToolResultBlock,
    ToolSpecOut,
)
from app.schemas.workflow import PurchaseRequestInput
from app.services import (
    access,
    audit,
    catalog,
    documents,
    finance,
    inventory,
    procurement,
    purchasing,
    reports,
    sales,
)
from app.services.auth import AuthContext
from app.services.commands import BusinessTime

# ---- Shared strict base input model -------------------------------------------------------


class ToolInput(BaseModel):
    """Forbids unknown fields so the model can never pass identity or privilege overrides."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("*", mode="before")
    @classmethod
    def _reject_nul_bytes(cls, value: Any) -> Any:
        if isinstance(value, str) and "\x00" in value:
            raise ValueError("String arguments must not contain NUL bytes")
        return value


class ToolOutput(BaseModel):
    model_config = ConfigDict(extra="allow")


# ---- Input schemas (18 typed tools) -------------------------------------------------------


class InventorySummaryInput(ToolInput):
    item_type: Literal["ALL", "RAW_MATERIAL", "FINISHED_GOOD"] | None = Field(
        "ALL",
        description=(
            "Filter by item type: ALL (default — both raw materials and finished goods), "
            "RAW_MATERIAL, or FINISHED_GOOD."
        ),
    )
    query: str | None = Field(
        None, max_length=100, description="Optional filter by item ID, SKU, or name"
    )


class EmptyInput(ToolInput):
    pass


class OpenPurchaseOrdersInput(ToolInput):
    vendor_query: str | None = Field(
        None, max_length=100, description="Optional vendor ID or name filter"
    )


class OutstandingReceivablesInput(ToolInput):
    customer_id: str | None = Field(
        None, max_length=40, description="Optional customer ID filter (e.g. CUST001)"
    )


class SalesSummaryInput(ToolInput):
    month: str | None = Field(
        None,
        max_length=7,
        description="Optional calendar month in YYYY-MM format (defaults to current business month)",
    )


class LookupQueryInput(ToolInput):
    query: str = Field("", max_length=100, description="ID or business name to search (empty lists all)")


class MaterialAvailabilityInput(ToolInput):
    material: str = Field(
        ..., min_length=1, max_length=100, description="Raw material ID (e.g. RM002) or name"
    )


class ExtractEmailInput(ToolInput):
    email_id: str | None = Field(
        None, max_length=64, description="Validated sample email ID (e.g. SYN-MAIL-001)"
    )
    raw_text: str | None = Field(
        None, max_length=4000, description="Pasted procurement email or request text"
    )


class DraftPurchaseRequestInput(ToolInput):
    material: str = Field(
        ..., min_length=1, max_length=100, description="Raw material ID (e.g. RM002) or business name"
    )
    vendor: str | None = Field(
        None,
        max_length=100,
        description=(
            "Vendor ID (e.g. VEND001) or business name; "
            "omit only if unknown or using preferred vendor"
        ),
    )
    use_preferred_vendor: bool = Field(
        False,
        description="Set true ONLY if the user explicitly asked to use the material's preferred vendor",
    )
    quantity: Annotated[
        Decimal,
        Field(
            gt=0,
            allow_inf_nan=False,
            le=Decimal("99999999999.999"),
            max_digits=14,
            decimal_places=3,
            description="Requested positive quantity",
        ),
    ]
    unit: str | None = Field(
        None, max_length=16, description="Unit of measure (e.g. KG); validated against material master"
    )
    priority: Literal["Low", "Normal", "High", "Urgent"] = Field("Normal")
    notes: str | None = Field(None, max_length=500, description="Brief factual business note")


class ProductionOrdersInput(ToolInput):
    status: Literal["Planned", "In Progress", "Completed", "Cancelled"] | None = Field(
        None,
        description=(
            "Optional production order status filter. "
            "Omit unless the user specifically asks for one status."
        ),
    )


class OrderStatusInput(ToolInput):
    order_id: str = Field(
        ...,
        min_length=2,
        max_length=40,
        description="Order identifier: SO-..., PO-..., PR-..., or MO-...",
    )


class PurchaseRequestStatusInput(ToolInput):
    pr_id: str | None = Field(
        None,
        max_length=40,
        description="Purchase request ID (e.g. PR-2026-001), or omit to list your accessible requests",
    )


class DocumentSearchInput(ToolInput):
    query: str = Field(
        "",
        max_length=200,
        description="Policy search keywords, or leave empty to list available company policy documents",
    )
    limit: int = Field(5, ge=1, le=5, description="Maximum excerpts to return (1-5)")


# ---- Runtime context passed into tool execution (never visible to LLM) --------------------


@dataclass
class ToolRuntime:
    db: Session
    human_ctx: AuthContext
    agent_ctx: AuthContext
    time: BusinessTime
    settings: Settings
    store: AssistantStore
    conversation: ConversationRecord
    extractor: ExtractorCallable | None = None
    source_channel: Literal["chat", "email"] = "chat"
    execution_events: list[ExecutionEvent] = field(default_factory=list)
    tool_results: list[ToolResultBlock] = field(default_factory=list)
    record_refs: list[RecordRef] = field(default_factory=list)
    policy_refs: list[PolicyRef] = field(default_factory=list)
    used_permissions: set[Permission] = field(default_factory=set)
    staged_draft: PendingDraft | None = None
    clarification_needed: bool = False
    permission_denied: bool = False
    called_signatures: set[str] = field(default_factory=set)
    tool_call_count: int = 0
    invalid_arg_attempts: dict[str, int] = field(default_factory=dict)

    def add_refs(self, refs: list[RecordRef]) -> None:
        seen = {(r.entity_type, r.entity_id) for r in self.record_refs}
        for r in refs:
            if (r.entity_type, r.entity_id) not in seen:
                self.record_refs.append(r)
                seen.add((r.entity_type, r.entity_id))

    def add_policy_refs(self, refs: list[PolicyRef]) -> None:
        seen = {(r.doc_id, r.heading) for r in self.policy_refs}
        for r in refs:
            if (r.doc_id, r.heading) not in seen:
                self.policy_refs.append(r)
                seen.add((r.doc_id, r.heading))


@dataclass
class ToolOutcome:
    title: str
    summary: str
    data: dict[str, Any]
    llm_payload: dict[str, Any]
    record_refs: list[RecordRef] = field(default_factory=list)
    policy_refs: list[PolicyRef] = field(default_factory=list)
    disclosures: list[str] = field(default_factory=list)
    integration_label: str | None = None
    required_permissions_used: frozenset[Permission] = field(default_factory=frozenset)
    clarification_needed: bool = False
    entity_type: str | None = None
    entity_id: str | None = None


@dataclass(frozen=True)
class ToolSpec:
    name: str
    capability_group: CapabilityGroup
    description: str
    action_label: str
    input_schema: type[BaseModel]
    output_schema: type[BaseModel]
    required_permissions: frozenset[Permission]
    access_mode: Literal["read"]
    business_service: str
    resource_scoping: str
    validation_behaviour: str
    audit_behaviour: str
    error_behaviour: str
    handler: Callable[[ToolRuntime, Any], ToolOutcome]


def _href(entity_type: str, entity_id: str) -> str | None:
    return {
        "raw_material": f"/raw-materials/{entity_id}",
        "product": f"/products/{entity_id}",
        "vendor": f"/vendors/{entity_id}",
        "customer": f"/customers/{entity_id}",
        "inventory_balance": f"/inventory/{entity_id}",
        "purchase_request": f"/purchase-requests/{entity_id}",
        "purchase_order": f"/purchase-orders/{entity_id}",
        "sales_order": f"/sales-orders/{entity_id}",
        "production_order": "/production-orders",
    }.get(entity_type)


def _ref(entity_type: str, entity_id: str, label: str) -> RecordRef:
    return RecordRef(
        entity_type=entity_type,
        entity_id=entity_id,
        label=label,
        href=_href(entity_type, entity_id),
    )


def _j(model: BaseModel) -> dict[str, Any]:
    return model.model_dump(mode="json")


# ---- Tool handlers: Business Intelligence -------------------------------------------------


def _h_inventory_summary(rt: ToolRuntime, args: InventorySummaryInput) -> ToolOutcome:
    effective_type = None if args.item_type in (None, "ALL") else args.item_type
    summary = inventory.inventory_summary(rt.db, rt.agent_ctx, as_of=rt.time.today)
    balances = inventory.list_balances(
        rt.db, rt.agent_ctx, item_type=effective_type, q=args.query, limit=100
    )
    items = [_j(b) for b in balances.items]
    data = {
        "as_of": rt.time.today.isoformat(),
        "item_type_filter": effective_type,
        "query_filter": args.query,
        "by_item_type": [_j(t) for t in summary.by_item_type],
        "by_warehouse": [_j(t) for t in summary.by_warehouse],
        "raw_material_summary": _j(summary.raw_materials),
        "balances": items,
        "total_balance_rows": balances.total,
        "unit_note": summary.note,
    }
    refs = [
        _ref("inventory_balance", b.inventory_id, f"{b.inventory_id} · {b.item.name}")
        for b in balances.items[:12]
    ]
    return ToolOutcome(
        title="Current inventory balances",
        summary=(
            f"{balances.total} inventory balance row(s) as of {rt.time.today.isoformat()}; "
            "units kept separate."
        ),
        data=data,
        llm_payload=data,
        record_refs=refs,
        disclosures=[summary.note],
        required_permissions_used=frozenset({Permission.INVENTORY_READ}),
        entity_type="inventory_balance",
    )


def _h_low_stock_materials(rt: ToolRuntime, _args: EmptyInput) -> ToolOutcome:
    rep = inventory.low_stock_report(rt.db, rt.agent_ctx, as_of=rt.time.today)
    materials = []
    refs: list[RecordRef] = []
    for m in rep.materials:
        refs.append(_ref("raw_material", m.material_id, f"{m.material_id} · {m.name}"))
        materials.append(
            {
                "material_id": m.material_id,
                "name": m.name,
                "unit": m.unit,
                "on_hand": str(m.on_hand),
                "material_reorder_level": str(m.material_reorder_level),
                "below_reorder": m.below_reorder,
                "shortfall": str(m.shortfall),
                "known_inbound_quantity": str(m.known_inbound_quantity),
                "unknown_inbound_exists": m.unknown_inbound_exists,
                "coverage_status": m.coverage_status.value,
                "remaining_shortfall": str(m.remaining_shortfall)
                if m.remaining_shortfall is not None
                else None,
                "preferred_vendor": _j(m.preferred_vendor) if m.preferred_vendor else None,
                "inbound_purchase_orders": [
                    {
                        "po_id": po.po_id,
                        "status": po.status,
                        "ordered_quantity": str(po.ordered_quantity),
                        "received_quantity": str(po.received_quantity)
                        if po.received_quantity is not None
                        else None,
                        "outstanding_quantity": str(po.outstanding_quantity)
                        if po.outstanding_quantity is not None
                        else None,
                        "outstanding_known": po.outstanding_known,
                        "unknown_reason": po.unknown_reason,
                    }
                    for po in m.inbound_purchase_orders
                ],
                "explanation": m.explanation,
            }
        )
    data = {
        "as_of": rep.as_of.isoformat(),
        "rule": rep.rule,
        "all_below_reorder_materials": rep.summary.below_reorder,
        "ts01_uncovered_materials": rep.summary.uncovered,
        "covered_by_known_inbound": rep.summary.covered_by_known_inbound,
        "inbound_unconfirmed": rep.summary.inbound_unconfirmed,
        "sufficient": rep.summary.sufficient,
        "materials": materials,
        "disclosures": rep.disclosures,
    }
    return ToolOutcome(
        title="Low-stock raw materials (BR05 / D1)",
        summary=(
            f"{len(rep.summary.below_reorder)} below reorder ({', '.join(rep.summary.below_reorder)}); "
            f"uncovered shortages: {', '.join(rep.summary.uncovered) or 'none'}; "
            f"inbound unconfirmed: {', '.join(rep.summary.inbound_unconfirmed) or 'none'}."
        ),
        data=data,
        llm_payload=data,
        record_refs=refs,
        disclosures=rep.disclosures,
        required_permissions_used=frozenset({Permission.INVENTORY_READ}),
        entity_type="raw_material",
    )


def _h_open_purchase_orders(rt: ToolRuntime, args: OpenPurchaseOrdersInput) -> ToolOutcome:
    rep = procurement.pending_purchase_orders(rt.db, rt.agent_ctx, as_of=rt.time.today)
    orders = rep.orders
    if args.vendor_query:
        q = args.vendor_query.lower()
        orders = [o for o in orders if q in o.vendor.id.lower() or q in o.vendor.name.lower()]
    open_prs = procurement.list_purchase_requests(rt.db, rt.agent_ctx, open_only=True, limit=50)
    refs = [_ref("purchase_order", o.po_id, f"{o.po_id} · {o.material.name}") for o in orders]
    data = {
        "as_of": rep.as_of.isoformat(),
        "definition": rep.definition,
        "open_count": sum(1 for o in orders if o.status == "Open"),
        "partially_received_count": sum(1 for o in orders if o.status == "Partially Received"),
        "overdue_count": sum(1 for o in orders if o.overdue),
        "unknown_outstanding_count": sum(1 for o in orders if not o.outstanding_known),
        "orders": [_j(o) for o in orders],
        "accessible_open_purchase_requests_count": open_prs.total,
        "restricted_fields": rep.restricted_fields,
    }
    disclosures = [rep.definition]
    if rep.restricted_fields:
        disclosures.append(
            f"Commercial value fields restricted for your role: {', '.join(rep.restricted_fields)}."
        )
    return ToolOutcome(
        title="Pending purchase orders",
        summary=(
            f"{len(orders)} pending purchase order(s) "
            f"({data['unknown_outstanding_count']} with unknown historical received quantity); "
            f"{open_prs.total} open purchase request(s) in your scope."
        ),
        data=data,
        llm_payload=data,
        record_refs=refs,
        disclosures=disclosures,
        required_permissions_used=(
            frozenset({Permission.PURCHASE_ORDER_READ, Permission.COMMERCIAL_READ})
            if rt.agent_ctx.has(Permission.COMMERCIAL_READ)
            else frozenset({Permission.PURCHASE_ORDER_READ})
        ),
        entity_type="purchase_order",
    )


def _h_outstanding_receivables(rt: ToolRuntime, args: OutstandingReceivablesInput) -> ToolOutcome:
    rep = finance.receivables_report(
        rt.db, rt.agent_ctx, as_of=rt.time.today, customer_id=args.customer_id
    )
    refs = [
        _ref("customer", c.customer.id, f"{c.customer.id} · {c.customer.name}") for c in rep.customers
    ]
    data = _j(rep)
    return ToolOutcome(
        title="Outstanding customer payments (Finance only)",
        summary=(
            f"AED {rep.totals.outstanding_aed:,.2f} outstanding "
            f"(AED {rep.totals.overdue_aed:,.2f} overdue) across "
            f"{rep.totals.customers_with_outstanding} customer(s)."
        ),
        data=data,
        llm_payload=data,
        record_refs=refs,
        disclosures=[rep.provenance.disclosure],
        required_permissions_used=frozenset({Permission.FINANCE_READ}),
        entity_type="customer_invoice",
    )


def _h_sales_summary(rt: ToolRuntime, args: SalesSummaryInput) -> ToolOutcome:
    rep = sales.monthly_sales(
        rt.db,
        rt.agent_ctx,
        as_of=rt.time.today,
        timezone=rt.settings.business_timezone,
        month=args.month,
    )
    refs = [_ref("sales_order", o.so_id, f"{o.so_id} · {o.customer.name}") for o in rep.orders]
    data = _j(rep)
    return ToolOutcome(
        title=f"Monthly sales order intake ({rep.current.month})",
        summary=(
            f"{rep.current.month} order intake (NOT collected/recognised revenue): "
            f"gross AED {rep.current.gross_order_intake_aed:,.2f} across "
            f"{rep.current.order_count} order(s) "
            f"(AED {rep.current.order_intake_excluding_on_hold_aed:,.2f} excluding on-hold; "
            f"previous month {rep.previous.month}: "
            f"AED {rep.previous.gross_order_intake_aed:,.2f})."
        ),
        data=data,
        llm_payload=data,
        record_refs=refs,
        disclosures=[rep.definition, *rep.disclosures],
        required_permissions_used=frozenset({Permission.SALES_READ, Permission.COMMERCIAL_READ}),
        entity_type="sales_order",
    )


def _h_orders_requiring_attention(rt: ToolRuntime, _args: EmptyInput) -> ToolOutcome:
    rep = sales.orders_requiring_attention(
        rt.db, rt.agent_ctx, as_of=rt.time.today, timezone=rt.settings.business_timezone
    )
    refs = [_ref("sales_order", o.so_id, f"{o.so_id} · {o.customer.name}") for o in rep.orders]
    compact_orders = [
        {
            "so_id": o.so_id,
            "customer": _j(o.customer),
            "product": _j(o.product),
            "status": o.status,
            "requested_delivery": o.requested_delivery.isoformat() if o.requested_delivery else None,
            "attention_level": o.attention.level.value,
            "is_blocked": o.attention.is_blocked,
            "is_overdue": o.attention.is_overdue,
            "is_at_risk": o.attention.is_at_risk,
            "reasons": [_j(r) for r in o.attention.reasons],
            "total_value_aed": str(o.total_value_aed) if o.total_value_aed is not None else None,
        }
        for o in rep.orders
    ]
    data = {
        "as_of": rep.as_of.isoformat(),
        "business_timezone": rep.business_timezone,
        "counts": rep.counts,
        "orders": compact_orders,
        "definitions": rep.definitions,
        "restricted_fields": rep.restricted_fields,
    }
    return ToolOutcome(
        title="Sales orders requiring attention",
        summary=(
            f"{rep.counts['total']} order(s) require attention as of {rep.as_of.isoformat()}: "
            f"blocked={rep.counts['BLOCKED']}, delayed={rep.counts['DELAYED']}, "
            f"at_risk={rep.counts['AT_RISK']}, overdue={rep.counts['overdue']}."
        ),
        data=data,
        llm_payload=data,
        record_refs=refs,
        disclosures=[
            f"Evaluated using business date {rep.as_of.isoformat()} ({rep.business_timezone})."
        ],
        required_permissions_used=(
            frozenset({Permission.SALES_READ, Permission.COMMERCIAL_READ})
            if rt.agent_ctx.has(Permission.COMMERCIAL_READ)
            else frozenset({Permission.SALES_READ})
        ),
        entity_type="sales_order",
    )


# ---- Tool handlers: Procurement -----------------------------------------------------------


def _h_find_material(rt: ToolRuntime, args: LookupQueryInput) -> ToolOutcome:
    if not args.query.strip():
        page = catalog.list_raw_materials(rt.db, rt.agent_ctx, as_of=rt.time.today, limit=50)
        items = [_j(m) for m in page.items]
        refs = [_ref("raw_material", m.material_id, f"{m.material_id} · {m.name}") for m in page.items]
        data = {"match_status": "list", "materials": items, "restricted_fields": page.restricted_fields}
        return ToolOutcome(
            title="Raw materials catalog",
            summary=f"{len(items)} raw material(s) available.",
            data=data,
            llm_payload=data,
            record_refs=refs,
            required_permissions_used=(
                frozenset({Permission.CATALOG_READ, Permission.COMMERCIAL_READ})
                if rt.agent_ctx.has(Permission.COMMERCIAL_READ)
                else frozenset({Permission.CATALOG_READ})
            ),
            entity_type="raw_material",
        )
    matches = purchasing.resolve(rt.db, rt.agent_ctx, "material", args.query)
    if not matches:
        all_mats = catalog.list_raw_materials(rt.db, rt.agent_ctx, as_of=rt.time.today, limit=20)
        data = {
            "match_status": "no_match",
            "query": args.query,
            "available_materials": [
                {"material_id": m.material_id, "name": m.name, "unit": m.unit} for m in all_mats.items
            ],
        }
        return ToolOutcome(
            title="Raw material lookup",
            summary=f"No raw material matched {args.query!r}.",
            data=data,
            llm_payload=data,
            clarification_needed=True,
            required_permissions_used=frozenset({Permission.CATALOG_READ}),
            entity_type="raw_material",
        )
    if len(matches) == 1:
        detail = catalog.get_raw_material(rt.db, rt.agent_ctx, matches[0].id, as_of=rt.time.today)
        data = {"match_status": "exact", "material": _j(detail)}
        return ToolOutcome(
            title=f"Raw material {detail.material_id} · {detail.name}",
            summary=f"Resolved {detail.material_id} ({detail.name}), unit {detail.unit}.",
            data=data,
            llm_payload=data,
            record_refs=[
                _ref("raw_material", detail.material_id, f"{detail.material_id} · {detail.name}")
            ],
            required_permissions_used=(
                frozenset({Permission.CATALOG_READ, Permission.COMMERCIAL_READ})
                if rt.agent_ctx.has(Permission.COMMERCIAL_READ)
                else frozenset({Permission.CATALOG_READ})
            ),
            entity_type="raw_material",
            entity_id=detail.material_id,
        )
    details = [catalog.get_raw_material(rt.db, rt.agent_ctx, m.id, as_of=rt.time.today) for m in matches]
    refs = [_ref("raw_material", d.material_id, f"{d.material_id} · {d.name}") for d in details]
    data = {
        "match_status": "ambiguous",
        "query": args.query,
        "candidates": [
            {
                "material_id": d.material_id,
                "name": d.name,
                "unit": d.unit,
                "preferred_vendor": _j(d.preferred_vendor) if d.preferred_vendor else None,
            }
            for d in details
        ],
    }
    return ToolOutcome(
        title="Ambiguous raw material match",
        summary=f"{len(details)} materials match {args.query!r}; user clarification required.",
        data=data,
        llm_payload=data,
        record_refs=refs,
        clarification_needed=True,
        required_permissions_used=frozenset({Permission.CATALOG_READ}),
        entity_type="raw_material",
    )


def _h_get_vendor(rt: ToolRuntime, args: LookupQueryInput) -> ToolOutcome:
    if not args.query.strip():
        page = catalog.list_vendors(rt.db, rt.agent_ctx, limit=50)
        items = [
            {**_j(v), "vendor_eligible": v.active, "br04_blocked": not v.active} for v in page.items
        ]
        refs = [_ref("vendor", v.vendor_id, f"{v.vendor_id} · {v.name}") for v in page.items]
        data = {"match_status": "list", "vendors": items}
        return ToolOutcome(
            title="Vendor directory",
            summary=f"{len(items)} vendor(s) found.",
            data=data,
            llm_payload=data,
            record_refs=refs,
            required_permissions_used=frozenset({Permission.CATALOG_READ}),
            entity_type="vendor",
        )
    matches = purchasing.resolve(rt.db, rt.agent_ctx, "vendor", args.query)
    if not matches:
        all_vendors = catalog.list_vendors(rt.db, rt.agent_ctx, limit=20)
        data = {
            "match_status": "no_match",
            "query": args.query,
            "available_vendors": [
                {
                    "vendor_id": v.vendor_id,
                    "name": v.name,
                    "status": v.status,
                    "vendor_eligible": v.active,
                }
                for v in all_vendors.items
            ],
        }
        return ToolOutcome(
            title="Vendor lookup",
            summary=f"No vendor matched {args.query!r}.",
            data=data,
            llm_payload=data,
            clarification_needed=True,
            required_permissions_used=frozenset({Permission.CATALOG_READ}),
            entity_type="vendor",
        )
    if len(matches) == 1:
        detail = catalog.get_vendor(rt.db, rt.agent_ctx, matches[0].id)
        data = {
            "match_status": "exact",
            "vendor_eligible": detail.active,
            "br04_blocked": not detail.active,
            "vendor": _j(detail),
        }
        return ToolOutcome(
            title=f"Vendor {detail.vendor_id} · {detail.name}",
            summary=(
                f"{detail.vendor_id} ({detail.name}): status={detail.status}, "
                f"lead time {detail.lead_time_days} days, eligible={detail.active}."
            ),
            data=data,
            llm_payload=data,
            record_refs=[_ref("vendor", detail.vendor_id, f"{detail.vendor_id} · {detail.name}")],
            disclosures=[detail.status_note] if detail.status_note else [],
            required_permissions_used=(
                frozenset({Permission.CATALOG_READ, Permission.COMMERCIAL_READ})
                if rt.agent_ctx.has(Permission.COMMERCIAL_READ)
                else frozenset({Permission.CATALOG_READ})
            ),
            entity_type="vendor",
            entity_id=detail.vendor_id,
        )
    details = [catalog.get_vendor(rt.db, rt.agent_ctx, m.id) for m in matches]
    refs = [_ref("vendor", d.vendor_id, f"{d.vendor_id} · {d.name}") for d in details]
    data = {
        "match_status": "ambiguous",
        "query": args.query,
        "candidates": [
            {
                "vendor_id": d.vendor_id,
                "name": d.name,
                "status": d.status,
                "vendor_eligible": d.active,
                "lead_time_days": d.lead_time_days,
            }
            for d in details
        ],
    }
    return ToolOutcome(
        title="Ambiguous vendor match",
        summary=f"{len(details)} vendors match {args.query!r}; user clarification required.",
        data=data,
        llm_payload=data,
        record_refs=refs,
        clarification_needed=True,
        required_permissions_used=frozenset({Permission.CATALOG_READ}),
        entity_type="vendor",
    )


def _h_check_material_availability(rt: ToolRuntime, args: MaterialAvailabilityInput) -> ToolOutcome:
    matches = purchasing.resolve(rt.db, rt.agent_ctx, "material", args.material)
    if not matches:
        return ToolOutcome(
            title="Material availability",
            summary=f"No raw material matched {args.material!r}.",
            data={"match_status": "no_match", "query": args.material},
            llm_payload={"match_status": "no_match", "query": args.material},
            clarification_needed=True,
            required_permissions_used=frozenset({Permission.CATALOG_READ, Permission.INVENTORY_READ}),
            entity_type="raw_material",
        )
    if len(matches) > 1:
        cands = [_j(m) for m in matches]
        return ToolOutcome(
            title="Ambiguous material for availability check",
            summary=f"{len(matches)} raw materials match {args.material!r}; ask user to clarify.",
            data={"match_status": "ambiguous", "query": args.material, "candidates": cands},
            llm_payload={"match_status": "ambiguous", "query": args.material, "candidates": cands},
            clarification_needed=True,
            required_permissions_used=frozenset({Permission.CATALOG_READ, Permission.INVENTORY_READ}),
            entity_type="raw_material",
        )
    pos = inventory.material_positions(
        rt.db, rt.agent_ctx, as_of=rt.time.today, material_ids=[matches[0].id]
    )[0]
    detail = catalog.get_raw_material(rt.db, rt.agent_ctx, matches[0].id, as_of=rt.time.today)
    data = {
        "as_of": rt.time.today.isoformat(),
        "material_id": pos.material_id,
        "name": pos.name,
        "unit": pos.unit,
        "unit_cost_aed": str(detail.unit_cost_aed) if detail.unit_cost_aed is not None else None,
        "on_hand": str(pos.on_hand),
        "material_reorder_level": str(pos.material_reorder_level),
        "below_reorder": pos.below_reorder,
        "shortfall": str(pos.shortfall),
        "known_inbound_quantity": str(pos.known_inbound_quantity),
        "unknown_inbound_exists": pos.unknown_inbound_exists,
        "coverage_status": pos.coverage_status.value,
        "remaining_shortfall": str(pos.remaining_shortfall)
        if pos.remaining_shortfall is not None
        else None,
        "preferred_vendor": _j(pos.preferred_vendor) if pos.preferred_vendor else None,
        "warehouses": [_j(w) for w in pos.warehouses],
        "inbound_purchase_orders": [_j(po) for po in pos.inbound_purchase_orders],
        "explanation": pos.explanation,
    }
    return ToolOutcome(
        title=f"Availability: {pos.material_id} · {pos.name}",
        summary=pos.explanation,
        data=data,
        llm_payload=data,
        record_refs=[_ref("raw_material", pos.material_id, f"{pos.material_id} · {pos.name}")],
        required_permissions_used=(
            frozenset(
                {Permission.CATALOG_READ, Permission.INVENTORY_READ, Permission.COMMERCIAL_READ}
            )
            if rt.agent_ctx.has(Permission.COMMERCIAL_READ)
            else frozenset({Permission.CATALOG_READ, Permission.INVENTORY_READ})
        ),
        entity_type="raw_material",
        entity_id=pos.material_id,
    )


def _h_list_sample_emails(rt: ToolRuntime, _args: EmptyInput) -> ToolOutcome:
    access.require(rt.db, rt.agent_ctx, Permission.PR_CREATE, resource="assistant.sample_emails")
    listing = list_sample_emails()
    data = _j(listing)
    return ToolOutcome(
        title="Sample mailbox messages",
        summary=f"{len(listing.emails)} sample email(s) available ({MAILBOX_INTEGRATION_LABEL}).",
        data=data,
        llm_payload=data,
        disclosures=[listing.disclosure],
        integration_label=MAILBOX_INTEGRATION_LABEL,
        required_permissions_used=frozenset({Permission.PR_CREATE}),
        entity_type="sample_email",
    )


def _h_extract_email(rt: ToolRuntime, args: ExtractEmailInput) -> ToolOutcome:
    access.require(rt.db, rt.agent_ctx, Permission.PR_CREATE, resource="assistant.extract_email")
    access.require(rt.db, rt.agent_ctx, Permission.CATALOG_READ, resource="assistant.extract_email")
    result: ExtractionResultOut = extract_purchase_request(
        rt.db,
        rt.agent_ctx,
        settings=rt.settings,
        email_id=args.email_id,
        raw_text=args.raw_text,
        extractor=rt.extractor,
    )
    if result.email_id:
        rt.source_channel = "email"
    refs: list[RecordRef] = []
    if result.resolved_material:
        refs.append(
            _ref(
                "raw_material",
                result.resolved_material.id,
                f"{result.resolved_material.id} · {result.resolved_material.name}",
            )
        )
    if result.resolved_vendor:
        refs.append(
            _ref(
                "vendor",
                result.resolved_vendor.id,
                f"{result.resolved_vendor.id} · {result.resolved_vendor.name}",
            )
        )
    data = _j(result)
    # Delimit untrusted free-text fields before handing them back to the main agent LLM.
    ext_llm = dict(data.get("extracted") or {})
    for field_name in ("material_text", "vendor_text", "notes"):
        if ext_llm.get(field_name):
            ext_llm[field_name] = wrap_untrusted_text(
                f"EXTRACTED {field_name.upper()}", str(ext_llm[field_name])
            )
    llm_payload = {
        **data,
        "email_subject": (
            wrap_untrusted_text("EMAIL SUBJECT", str(data["email_subject"]))
            if data.get("email_subject")
            else None
        ),
        "email_from": (
            wrap_untrusted_text("EMAIL FROM", str(data["email_from"]))
            if data.get("email_from")
            else None
        ),
        "extracted": ext_llm,
        "ambiguities": [
            wrap_untrusted_text("AMBIGUITY", str(a)) for a in data.get("ambiguities", [])
        ],
    }
    # Audit extraction with non-sensitive metadata only (no raw email text).
    audit.record(
        rt.db,
        action="assistant.email_extracted",
        outcome="success",
        actor_employee_id=rt.agent_ctx.employee_id,
        actor_type=rt.agent_ctx.actor_type,
        on_behalf_of_employee_id=rt.human_ctx.employee_id,
        entity_type="sample_email" if result.email_id else "chat_extraction",
        entity_id=result.email_id,
        details={
            "conversation_id": rt.conversation.conversation_id,
            "email_id": result.email_id,
            "injection_detected": result.prompt_injection_detected,
            "material_id": result.resolved_material.id if result.resolved_material else None,
            "vendor_id": result.resolved_vendor.id if result.resolved_vendor else None,
        },
    )
    rt.db.commit()
    summary_parts = []
    if result.prompt_injection_detected:
        summary_parts.append("Prompt-injection attempt detected and ignored.")
    if result.resolved_material:
        summary_parts.append(
            f"Material: {result.resolved_material.id} ({result.resolved_material.name})."
        )
    if result.resolved_vendor:
        summary_parts.append(f"Vendor: {result.resolved_vendor.id} ({result.resolved_vendor.name}).")
    if result.extracted.quantity is not None:
        summary_parts.append(
            f"Quantity: {result.extracted.quantity.normalize():f} {result.extracted.unit or ''}."
        )
    if result.missing_fields:
        summary_parts.append(f"Missing: {', '.join(result.missing_fields)}.")
    if result.ambiguities:
        summary_parts.append(f"Ambiguous: {'; '.join(result.ambiguities)}")
    return ToolOutcome(
        title="Structured purchase request extraction",
        summary=" ".join(summary_parts) or "Extraction completed.",
        data=data,
        llm_payload=llm_payload,
        record_refs=refs,
        disclosures=result.disclosures,
        integration_label=MAILBOX_INTEGRATION_LABEL if result.email_id else None,
        clarification_needed=not result.ready_to_draft,
        required_permissions_used=frozenset({Permission.PR_CREATE, Permission.CATALOG_READ}),
        entity_type="sample_email" if result.email_id else None,
        entity_id=result.email_id,
    )


def _h_draft_purchase_request(rt: ToolRuntime, args: DraftPurchaseRequestInput) -> ToolOutcome:
    access.require(rt.db, rt.agent_ctx, Permission.PR_CREATE, resource="purchase_requests.preview")

    # 1. Resolve material server-side (never guess on ambiguity).
    mat_matches = purchasing.resolve(rt.db, rt.agent_ctx, "material", args.material)
    if not mat_matches:
        all_mats = catalog.list_raw_materials(rt.db, rt.agent_ctx, as_of=rt.time.today, limit=20)
        data = {
            "draft_status": "no_match",
            "field": "material",
            "query": args.material,
            "available_materials": [
                {"material_id": m.material_id, "name": m.name, "unit": m.unit} for m in all_mats.items
            ],
        }
        return ToolOutcome(
            title="Material not found",
            summary=(
                f"Could not find a raw material matching {args.material!r}. "
                "Please specify an existing material."
            ),
            data=data,
            llm_payload=data,
            clarification_needed=True,
            required_permissions_used=frozenset({Permission.PR_CREATE, Permission.CATALOG_READ}),
        )
    if len(mat_matches) > 1:
        data = {
            "draft_status": "ambiguous",
            "field": "material",
            "query": args.material,
            "candidates": [_j(m) for m in mat_matches],
        }
        return ToolOutcome(
            title="Clarification required: material",
            summary=f"Multiple materials match {args.material!r}; ask the user which one to order.",
            data=data,
            llm_payload=data,
            clarification_needed=True,
            required_permissions_used=frozenset({Permission.PR_CREATE, Permission.CATALOG_READ}),
        )

    mat_detail = catalog.get_raw_material(rt.db, rt.agent_ctx, mat_matches[0].id, as_of=rt.time.today)

    # 2. Resolve vendor server-side (never silently pick among multiple vendors).
    vendor_id: str | None = None
    vendor_source: str | None = None
    if args.vendor and args.vendor.strip():
        vend_matches = purchasing.resolve(rt.db, rt.agent_ctx, "vendor", args.vendor)
        if not vend_matches:
            all_vendors = catalog.list_vendors(rt.db, rt.agent_ctx, limit=20)
            data = {
                "draft_status": "no_match",
                "field": "vendor",
                "query": args.vendor,
                "preferred_vendor": _j(mat_detail.preferred_vendor)
                if mat_detail.preferred_vendor
                else None,
                "available_vendors": [
                    {
                        "vendor_id": v.vendor_id,
                        "name": v.name,
                        "status": v.status,
                        "vendor_eligible": v.active,
                    }
                    for v in all_vendors.items
                ],
            }
            return ToolOutcome(
                title="Vendor not found",
                summary=(
                    f"Could not find a vendor matching {args.vendor!r}. "
                    "Ask the user to select an eligible vendor."
                ),
                data=data,
                llm_payload=data,
                clarification_needed=True,
                required_permissions_used=frozenset({Permission.PR_CREATE, Permission.CATALOG_READ}),
            )
        if len(vend_matches) > 1:
            data = {
                "draft_status": "ambiguous",
                "field": "vendor",
                "query": args.vendor,
                "candidates": [_j(v) for v in vend_matches],
            }
            return ToolOutcome(
                title="Clarification required: vendor",
                summary=f"Multiple vendors match {args.vendor!r}; ask the user which vendor to use.",
                data=data,
                llm_payload=data,
                clarification_needed=True,
                required_permissions_used=frozenset({Permission.PR_CREATE, Permission.CATALOG_READ}),
            )
        vendor_id = vend_matches[0].id
        vendor_source = "user_specified"
    elif args.use_preferred_vendor and mat_detail.preferred_vendor is not None:
        vendor_id = mat_detail.preferred_vendor.id
        vendor_source = f"preferred_vendor_suggested ({mat_detail.preferred_vendor.status or 'unknown'})"
    else:
        all_vendors = catalog.list_vendors(rt.db, rt.agent_ctx, status="Active", limit=20)
        data = {
            "draft_status": "clarification_required",
            "field": "vendor",
            "material": {
                "material_id": mat_detail.material_id,
                "name": mat_detail.name,
                "unit": mat_detail.unit,
            },
            "preferred_vendor": _j(mat_detail.preferred_vendor) if mat_detail.preferred_vendor else None,
            "active_vendors": [
                {
                    "vendor_id": v.vendor_id,
                    "name": v.name,
                    "status": v.status,
                    "lead_time_days": v.lead_time_days,
                }
                for v in all_vendors.items
            ],
            "message": (
                "No vendor was specified. Please confirm whether to use the material's preferred "
                "vendor (if active) or choose one of the active vendors listed."
            ),
        }
        return ToolOutcome(
            title="Clarification required: vendor selection",
            summary=(
                "Vendor was not specified; offering preferred vendor and "
                "active vendor options for user choice."
            ),
            data=data,
            llm_payload=data,
            clarification_needed=True,
            required_permissions_used=frozenset({Permission.PR_CREATE, Permission.CATALOG_READ}),
        )

    # 3. Deterministic preview via purchasing.preview (NEVER commits).
    effective_unit = (args.unit or mat_detail.unit).strip().upper()
    canonical_input = PurchaseRequestInput(
        material_id=mat_detail.material_id,
        vendor_id=vendor_id,
        quantity=args.quantity,
        unit=effective_unit,
        priority=args.priority,
        notes=args.notes,
    )
    preview = purchasing.preview(rt.db, rt.agent_ctx, canonical_input, time=rt.time, tz=rt.settings.tz)
    refs = [
        _ref("raw_material", mat_detail.material_id, f"{mat_detail.material_id} · {mat_detail.name}"),
        _ref(
            "vendor", vendor_id, f"{vendor_id} · {preview.vendor.name if preview.vendor else vendor_id}"
        ),
    ]
    if preview.duplicate:
        refs.append(
            _ref("purchase_request", preview.duplicate.pr_id, f"Existing {preview.duplicate.pr_id}")
        )

    if not preview.can_submit:
        issue_codes = [i.code for i in preview.issues]
        audit.record(
            rt.db,
            action="assistant.draft_rejected",
            outcome="denied",
            actor_employee_id=rt.agent_ctx.employee_id,
            actor_type=rt.agent_ctx.actor_type,
            on_behalf_of_employee_id=rt.human_ctx.employee_id,
            entity_type="purchase_request",
            entity_id=preview.duplicate.pr_id if preview.duplicate else None,
            details={
                "conversation_id": rt.conversation.conversation_id,
                "material_id": mat_detail.material_id,
                "vendor_id": vendor_id,
                "codes": issue_codes,
            },
        )
        rt.db.commit()
        data = {
            "draft_status": "blocked_by_validation",
            "can_submit": False,
            "vendor_eligible": bool(preview.vendor and preview.vendor.status == "Active"),
            "approval_stages_required": len(preview.approval_stages),
            "preview": _j(preview),
        }
        issue_msgs = "; ".join(i.message for i in preview.issues)
        return ToolOutcome(
            title="Purchase request cannot be submitted",
            summary=f"Blocked by deterministic validation: {issue_msgs}",
            data=data,
            llm_payload=data,
            record_refs=refs,
            disclosures=["No purchase request or draft was created."],
            required_permissions_used=frozenset({Permission.PR_CREATE, Permission.COMMERCIAL_READ}),
            entity_type="purchase_request",
        )

    # 4. Stage server-generated draft bound to this user + conversation.
    disclosures = [
        "Non-binding server-calculated draft: "
        "no purchase request or financial commitment has been created.",
        "Explicit user confirmation via the confirmation control is required to submit.",
    ]
    if vendor_source and vendor_source.startswith("preferred_vendor"):
        disclosures.append(f"Vendor was proposed from the material's preferred vendor ({vendor_id}).")
    if rt.source_channel == "email":
        disclosures.append(MAILBOX_INTEGRATION_LABEL)

    pending, superseded_id = rt.store.stage_draft(
        rt.conversation,
        rt.human_ctx,
        canonical_input=canonical_input,
        preview=preview,
        source_channel=rt.source_channel,
        vendor_source=vendor_source,
        disclosures=disclosures,
        now=rt.time.now,
        ttl_minutes=rt.settings.assistant_draft_ttl_minutes,
    )
    if superseded_id is not None:
        audit.record(
            rt.db,
            action="assistant.draft_cancelled",
            outcome="success",
            actor_employee_id=rt.human_ctx.employee_id,
            actor_type="human",
            entity_type="purchase_request_draft",
            entity_id=superseded_id,
            details={
                "conversation_id": rt.conversation.conversation_id,
                "draft_id": superseded_id,
                "reason": "superseded",
            },
        )
    rt.staged_draft = pending
    draft_out: PurchaseRequestDraftOut = pending.to_out(rt.time.now)

    audit.record(
        rt.db,
        action="assistant.draft_created",
        outcome="success",
        actor_employee_id=rt.agent_ctx.employee_id,
        actor_type=rt.agent_ctx.actor_type,
        on_behalf_of_employee_id=rt.human_ctx.employee_id,
        entity_type="purchase_request_draft",
        entity_id=pending.draft_id,
        details={
            "conversation_id": rt.conversation.conversation_id,
            "draft_id": pending.draft_id,
            "material_id": canonical_input.material_id,
            "vendor_id": canonical_input.vendor_id,
            "quantity": str(canonical_input.quantity),
            "unit": preview.unit,
            "total_value_aed": str(preview.total_value_aed)
            if preview.total_value_aed is not None
            else None,
            "channel": rt.source_channel,
        },
    )
    rt.db.commit()

    stage_summary = " -> ".join(
        f"{s.approval_level} ({s.approver.name if s.approver else 'NO ELIGIBLE APPROVER'})"
        for s in preview.approval_stages
    )
    data = {
        "draft_status": "pending_confirmation",
        "can_submit": True,
        "vendor_eligible": True,
        "approval_stages_required": len(preview.approval_stages),
        "draft": _j(draft_out),
    }
    v_name = preview.vendor.name if preview.vendor else vendor_id
    return ToolOutcome(
        title=f"Validated purchase request draft ({pending.draft_id})",
        summary=(
            f"Draft ready for confirmation: {canonical_input.quantity.normalize():f} "
            f"{preview.unit} of {mat_detail.material_id} ({mat_detail.name}) from "
            f"{vendor_id} ({v_name}), total AED {preview.total_value_aed:,.2f}. "
            f"Approval stages: {stage_summary}."
            if preview.total_value_aed is not None
            else f"Draft {pending.draft_id} ready for confirmation."
        ),
        data=data,
        llm_payload=data,
        record_refs=refs,
        disclosures=disclosures,
        required_permissions_used=frozenset({Permission.PR_CREATE, Permission.COMMERCIAL_READ}),
        entity_type="purchase_request_draft",
        entity_id=pending.draft_id,
    )


# ---- Tool handlers: Operations ------------------------------------------------------------


def _h_production_orders(rt: ToolRuntime, args: ProductionOrdersInput) -> ToolOutcome:
    if args.status:
        page = sales.list_production_orders(
            rt.db, rt.agent_ctx, as_of=rt.time.today, status=args.status, limit=100
        )
        orders = page.items
        data = {
            "as_of": rt.time.today.isoformat(),
            "status_filter": args.status,
            "total": page.total,
            "orders": [_j(o) for o in orders],
        }
    else:
        rep = sales.production_status(rt.db, rt.agent_ctx, as_of=rt.time.today)
        orders = rep.orders
        data = _j(rep)
    refs = [_ref("production_order", o.mo_id, f"{o.mo_id} · {o.product.name}") for o in orders]
    return ToolOutcome(
        title="Production orders",
        summary=f"{len(orders)} production order(s) as of {rt.time.today.isoformat()}.",
        data=data,
        llm_payload=data,
        record_refs=refs,
        required_permissions_used=frozenset({Permission.PRODUCTION_READ}),
        entity_type="production_order",
    )


def _h_order_status(rt: ToolRuntime, args: OrderStatusInput) -> ToolOutcome:
    oid = args.order_id.strip().upper()
    if oid.startswith("SO-"):
        detail = sales.get_sales_order(rt.db, rt.agent_ctx, oid, as_of=rt.time.today)
        data = {"entity_type": "sales_order", "order": _j(detail)}
        return ToolOutcome(
            title=f"Sales order {detail.so_id}",
            summary=(
                f"{detail.so_id} ({detail.customer.name}): status={detail.status}, "
                f"attention={detail.attention.level.value}, blocked={detail.attention.is_blocked}, "
                f"overdue={detail.attention.is_overdue}, at_risk={detail.attention.is_at_risk}."
            ),
            data=data,
            llm_payload=data,
            record_refs=[_ref("sales_order", detail.so_id, f"{detail.so_id} · {detail.customer.name}")],
            required_permissions_used=(
                frozenset({Permission.SALES_READ, Permission.COMMERCIAL_READ})
                if rt.agent_ctx.has(Permission.COMMERCIAL_READ)
                else frozenset({Permission.SALES_READ})
            ),
            entity_type="sales_order",
            entity_id=detail.so_id,
        )
    if oid.startswith("PO-"):
        detail = procurement.get_purchase_order(rt.db, rt.agent_ctx, oid, as_of=rt.time.today)
        data = {"entity_type": "purchase_order", "order": _j(detail)}
        return ToolOutcome(
            title=f"Purchase order {detail.po_id}",
            summary=(
                f"{detail.po_id} ({detail.vendor.name}): status={detail.status}, "
                f"ordered={detail.quantity.normalize():f} {detail.unit}, "
                f"outstanding_known={detail.outstanding_known}."
            ),
            data=data,
            llm_payload=data,
            record_refs=[
                _ref("purchase_order", detail.po_id, f"{detail.po_id} · {detail.material.name}")
            ],
            disclosures=[detail.receipt_note] if detail.receipt_note else [],
            required_permissions_used=(
                frozenset({Permission.PURCHASE_ORDER_READ, Permission.COMMERCIAL_READ})
                if rt.agent_ctx.has(Permission.COMMERCIAL_READ)
                else frozenset({Permission.PURCHASE_ORDER_READ})
            ),
            entity_type="purchase_order",
            entity_id=detail.po_id,
        )
    if oid.startswith("PR-"):
        detail = procurement.get_purchase_request(rt.db, rt.agent_ctx, oid)
        data = {"entity_type": "purchase_request", "order": _j(detail)}
        pr_perms: set[Permission] = set()
        if rt.human_ctx.has(Permission.COMMERCIAL_READ):
            pr_perms.add(Permission.COMMERCIAL_READ)
        if detail.requester.id != rt.human_ctx.employee_id:
            if rt.human_ctx.has(Permission.PR_READ_ALL):
                pr_perms.add(Permission.PR_READ_ALL)
            elif rt.human_ctx.has(Permission.APPROVAL_DECIDE):
                pr_perms.add(Permission.APPROVAL_DECIDE)
        return ToolOutcome(
            title=f"Purchase request {detail.pr_id}",
            summary=f"{detail.pr_id}: status={detail.status}, stage={detail.current_stage or 'none'}.",
            data=data,
            llm_payload=data,
            record_refs=[
                _ref("purchase_request", detail.pr_id, f"{detail.pr_id} · {detail.material.name}")
            ],
            required_permissions_used=frozenset(pr_perms),
            entity_type="purchase_request",
            entity_id=detail.pr_id,
        )
    if oid.startswith("MO-"):
        detail = sales.get_production_order(rt.db, rt.agent_ctx, oid, as_of=rt.time.today)
        data = {"entity_type": "production_order", "order": _j(detail)}
        return ToolOutcome(
            title=f"Production order {detail.mo_id}",
            summary=(
                f"{detail.mo_id} ({detail.product.name}): status={detail.status}, "
                f"behind_schedule={detail.behind_schedule}."
            ),
            data=data,
            llm_payload=data,
            record_refs=[
                _ref("production_order", detail.mo_id, f"{detail.mo_id} · {detail.product.name}")
            ],
            required_permissions_used=frozenset({Permission.PRODUCTION_READ}),
            entity_type="production_order",
            entity_id=detail.mo_id,
        )
    raise NotFound(
        f"Unrecognised order identifier {args.order_id!r}. "
        "Supported prefixes are SO-, PO-, PR-, and MO-."
    )


def _h_purchase_request_status(rt: ToolRuntime, args: PurchaseRequestStatusInput) -> ToolOutcome:
    if args.pr_id and args.pr_id.strip():
        detail = procurement.get_purchase_request(rt.db, rt.agent_ctx, args.pr_id.strip().upper())
        data = {"purchase_request": _j(detail)}
        pr_perms: set[Permission] = set()
        if rt.human_ctx.has(Permission.COMMERCIAL_READ):
            pr_perms.add(Permission.COMMERCIAL_READ)
        if detail.requester.id != rt.human_ctx.employee_id:
            if rt.human_ctx.has(Permission.PR_READ_ALL):
                pr_perms.add(Permission.PR_READ_ALL)
            elif rt.human_ctx.has(Permission.APPROVAL_DECIDE):
                pr_perms.add(Permission.APPROVAL_DECIDE)
        return ToolOutcome(
            title=f"Purchase request {detail.pr_id}",
            summary=(
                f"{detail.pr_id}: {detail.status} "
                f"({detail.quantity.normalize():f} {detail.unit} {detail.material.name})."
            ),
            data=data,
            llm_payload=data,
            record_refs=[
                _ref("purchase_request", detail.pr_id, f"{detail.pr_id} · {detail.material.name}")
            ],
            required_permissions_used=frozenset(pr_perms),
            entity_type="purchase_request",
            entity_id=detail.pr_id,
        )
    page = procurement.list_purchase_requests(rt.db, rt.agent_ctx, limit=25)
    refs = [_ref("purchase_request", p.pr_id, f"{p.pr_id} · {p.status}") for p in page.items]
    data = {
        "total": page.total,
        "items": [_j(p) for p in page.items],
        "restricted_fields": page.restricted_fields,
    }
    list_perms: set[Permission] = set()
    if rt.human_ctx.has(Permission.COMMERCIAL_READ):
        list_perms.add(Permission.COMMERCIAL_READ)
    if any(p.requester.id != rt.human_ctx.employee_id for p in page.items):
        if rt.human_ctx.has(Permission.PR_READ_ALL):
            list_perms.add(Permission.PR_READ_ALL)
        elif rt.human_ctx.has(Permission.APPROVAL_DECIDE):
            list_perms.add(Permission.APPROVAL_DECIDE)
    return ToolOutcome(
        title="Accessible purchase requests",
        summary=f"{page.total} purchase request(s) accessible to you.",
        data=data,
        llm_payload=data,
        record_refs=refs,
        required_permissions_used=frozenset(list_perms),
        entity_type="purchase_request",
    )


def _h_inventory_shortages(rt: ToolRuntime, _args: EmptyInput) -> ToolOutcome:
    low = inventory.low_stock_report(rt.db, rt.agent_ctx, as_of=rt.time.today)
    fg_shortfalls: list[dict[str, Any]] = []
    refs = [_ref("raw_material", m.material_id, f"{m.material_id} · {m.name}") for m in low.materials]
    if rt.agent_ctx.has(Permission.SALES_READ):
        for so in sales.evaluate_orders(rt.db, rt.agent_ctx, as_of=rt.time.today):
            fg_reasons = [
                r
                for r in so.attention.reasons
                if r.code
                in ("FINISHED_GOODS_SHORTFALL", "NO_FINISHED_GOODS_RECORD", "PENDING_INVENTORY")
            ]
            if fg_reasons:
                refs.append(_ref("sales_order", so.so_id, f"{so.so_id} · {so.product.name}"))
                fg_shortfalls.append(
                    {
                        "so_id": so.so_id,
                        "sku": so.product.id,
                        "product_name": so.product.name,
                        "ordered_quantity": str(so.quantity),
                        "unit": so.unit,
                        "finished_goods_on_hand": str(so.finished_goods_on_hand)
                        if so.finished_goods_on_hand is not None
                        else None,
                        "reasons": [_j(r) for r in fg_reasons],
                    }
                )
    data = {
        "as_of": rt.time.today.isoformat(),
        "raw_material_summary": _j(low.summary),
        "raw_material_shortages": [
            {
                "material_id": m.material_id,
                "name": m.name,
                "on_hand": str(m.on_hand),
                "reorder_level": str(m.material_reorder_level),
                "unit": m.unit,
                "below_reorder": m.below_reorder,
                "coverage_status": m.coverage_status.value,
                "shortfall": str(m.shortfall),
                "remaining_shortfall": str(m.remaining_shortfall)
                if m.remaining_shortfall is not None
                else None,
                "explanation": m.explanation,
            }
            for m in low.materials
        ],
        "finished_goods_shortfalls": fg_shortfalls,
        "disclosures": low.disclosures,
    }
    return ToolOutcome(
        title="Inventory shortages (raw materials and finished goods)",
        summary=(
            f"{len(low.summary.below_reorder)} raw material(s) below reorder "
            f"(uncovered: {', '.join(low.summary.uncovered) or 'none'}); "
            f"{len(fg_shortfalls)} sales order(s) with finished-goods shortfall or pending inventory."
        ),
        data=data,
        llm_payload=data,
        record_refs=refs,
        disclosures=low.disclosures,
        required_permissions_used=frozenset({Permission.INVENTORY_READ}),
        entity_type="inventory_balance",
    )


def _h_pending_tasks(rt: ToolRuntime, _args: EmptyInput) -> ToolOutcome:
    tl = reports.derive_tasks(
        rt.db, rt.agent_ctx, as_of=rt.time.today, timezone=rt.settings.business_timezone
    )
    refs = [_ref(t.entity_type, t.entity_id, t.title) for t in tl.tasks]
    data = _j(tl)
    req_perms: set[Permission] = set()
    task_perm_map = {
        "COLLECT_OVERDUE_RECEIVABLE": Permission.FINANCE_READ,
        "APPROVAL_DECISION": Permission.APPROVAL_DECIDE,
        "HOLD_REVIEW": Permission.SO_HOLD_REVIEW,
        "RESOLVE_BLOCKED_APPROVAL": Permission.ADMIN_APPROVAL_CONFIG,
        "REPLENISH_MATERIAL": Permission.INVENTORY_READ,
        "CONFIRM_INBOUND_QUANTITY": Permission.INVENTORY_READ,
        "EXPEDITE_PURCHASE_ORDER": Permission.PURCHASE_ORDER_READ,
        "ORDER_FOLLOW_UP": Permission.SALES_READ,
        "PRODUCTION_FOLLOW_UP": Permission.PRODUCTION_READ,
    }
    for t in tl.tasks:
        perm = task_perm_map.get(t.task_type)
        if perm is not None:
            req_perms.add(perm)
    return ToolOutcome(
        title="Pending operational tasks",
        summary=f"{len(tl.tasks)} role-scoped operational task(s) derived as of {tl.as_of.isoformat()}.",
        data=data,
        llm_payload=data,
        record_refs=refs,
        disclosures=[tl.derivation],
        required_permissions_used=frozenset(req_perms),
    )


def _h_search_documents(rt: ToolRuntime, args: DocumentSearchInput) -> ToolOutcome:
    if not args.query.strip() or args.query.strip() in ("*", "list", "all"):
        listing = documents.list_documents(rt.db, rt.agent_ctx)
        data = _j(listing)
        policy_refs = [
            PolicyRef(
                doc_id=d.doc_id,
                title=d.title,
                heading=None,
                classification=d.classification,
                excerpt=f"{d.doc_type} · effective {d.effective_date or 'n/a'}",
                source_label=listing.source_label,
            )
            for d in listing.documents
        ]
        list_doc_perms = {Permission.DOCS_READ}
        if any(d.classification == "FINANCE_RESTRICTED" for d in listing.documents):
            list_doc_perms.add(Permission.FINANCE_READ)
        return ToolOutcome(
            title="Authorised company policy documents",
            summary=f"{len(listing.documents)} policy document(s) available ({listing.source_label}).",
            data=data,
            llm_payload=data,
            policy_refs=policy_refs,
            disclosures=[listing.disclosure],
            integration_label=listing.source_label,
            required_permissions_used=frozenset(list_doc_perms),
            entity_type="document",
        )

    res = documents.search_documents(rt.db, rt.agent_ctx, query=args.query, limit=args.limit)
    policy_refs = [
        PolicyRef(
            doc_id=h.doc_id,
            title=h.title,
            heading=h.heading,
            classification=h.classification,
            excerpt=h.excerpt,
            source_label=res.source_label,
        )
        for h in res.hits
    ]
    ui_data = _j(res)
    # Delimit untrusted title, heading, and excerpt fields for the LLM.
    llm_hits = [
        {
            "doc_id": h.doc_id,
            "title": wrap_untrusted_text(f"POLICY TITLE {h.doc_id}", h.title),
            "heading": (
                wrap_untrusted_text(f"POLICY HEADING {h.doc_id}", h.heading)
                if h.heading
                else None
            ),
            "classification": h.classification,
            "record_source": h.record_source,
            "excerpt": wrap_untrusted_text(f"POLICY DOCUMENT {h.doc_id}", h.excerpt),
        }
        for h in res.hits
    ]
    llm_payload = {
        "query": res.query,
        "source_label": res.source_label,
        "disclosure": res.disclosure,
        "total_hits": res.total_hits,
        "hits": llm_hits,
    }
    req_perms = {Permission.DOCS_READ}
    if any(h.classification == "FINANCE_RESTRICTED" for h in res.hits):
        req_perms.add(Permission.FINANCE_READ)
    return ToolOutcome(
        title=f"Policy search: {res.query}",
        summary=(
            f"Found {res.total_hits} matching policy section(s) ({res.source_label})."
            if res.total_hits
            else f"No matching policy document found for {res.query!r}."
        ),
        data=ui_data,
        llm_payload=llm_payload,
        policy_refs=policy_refs,
        disclosures=[res.disclosure],
        integration_label=res.source_label,
        required_permissions_used=frozenset(req_perms),
        entity_type="document",
    )


# ---- Explicit Registry (18 typed read/preview tools; zero forbidden tools) ----------------

TOOL_SPECS: tuple[ToolSpec, ...] = (
    # ---- Business Intelligence (6) ----
    ToolSpec(
        name="get_inventory_summary",
        capability_group="business_intelligence",
        description=(
            "Get current inventory balances and totals by item type and warehouse "
            "(units kept separate)."
        ),
        action_label="Retrieving inventory summary",
        input_schema=InventorySummaryInput,
        output_schema=ToolOutput,
        required_permissions=frozenset({Permission.INVENTORY_READ}),
        access_mode="read",
        business_service="inventory.inventory_summary, inventory.list_balances",
        resource_scoping="All warehouse balances visible to inventory:read holders; units never mixed.",
        validation_behaviour="Pydantic validates optional item_type enum and query length.",
        audit_behaviour="Audits assistant.tool_called with outcome and duration.",
        error_behaviour="Returns structured tool error on invalid arguments or DB failure.",
        handler=_h_inventory_summary,
    ),
    ToolSpec(
        name="get_low_stock_materials",
        capability_group="business_intelligence",
        description=(
            "Check which raw materials are below reorder level (BR05/D1), distinguishing "
            "uncovered shortages, inbound cover, and unconfirmed inbound POs."
        ),
        action_label="Checking low-stock raw materials",
        input_schema=EmptyInput,
        output_schema=ToolOutput,
        required_permissions=frozenset({Permission.INVENTORY_READ}),
        access_mode="read",
        business_service="inventory.low_stock_report",
        resource_scoping="Raw material positions visible to inventory:read holders.",
        validation_behaviour="Rejects unexpected arguments.",
        audit_behaviour="Audits assistant.tool_called with outcome and duration.",
        error_behaviour=(
            "Returns structured error; preserves TS01 disclosure and RM001 unconfirmed status."
        ),
        handler=_h_low_stock_materials,
    ),
    ToolSpec(
        name="list_open_purchase_orders",
        capability_group="business_intelligence",
        description=(
            "List pending (Open and Partially Received) purchase orders, overdue flags, "
            "unknown historical received quantities, and open PR count."
        ),
        action_label="Retrieving pending purchase orders",
        input_schema=OpenPurchaseOrdersInput,
        output_schema=ToolOutput,
        required_permissions=frozenset({Permission.PURCHASE_ORDER_READ}),
        access_mode="read",
        business_service="procurement.pending_purchase_orders, procurement.list_purchase_requests",
        resource_scoping="PO commercial values filtered by commercial:read; open PR count row-scoped.",
        validation_behaviour="Optional vendor_query string length bounded.",
        audit_behaviour="Audits assistant.tool_called.",
        error_behaviour="Preserves outstanding_known=false for legacy PO-2026-101.",
        handler=_h_open_purchase_orders,
    ),
    ToolSpec(
        name="get_outstanding_receivables",
        capability_group="business_intelligence",
        description=(
            "Get Finance-restricted outstanding customer payments, overdue totals, "
            "and aging buckets (synthetic supplement)."
        ),
        action_label="Checking customer receivables",
        input_schema=OutstandingReceivablesInput,
        output_schema=ToolOutput,
        required_permissions=frozenset({Permission.FINANCE_READ}),
        access_mode="read",
        business_service="finance.receivables_report",
        resource_scoping="Strictly Finance role (finance:read); denied for Employee, Manager, Admin.",
        validation_behaviour=(
            "Optional customer_id bounded; permission re-checked in executor and service."
        ),
        audit_behaviour="Audits tool call and logs authz.permission_denied without leaking amounts.",
        error_behaviour="Returns 403/denied with no financial figures for unauthorised callers.",
        handler=_h_outstanding_receivables,
    ),
    ToolSpec(
        name="get_sales_summary",
        capability_group="business_intelligence",
        description=(
            "Get monthly sales order intake (booked SO value by month in Asia/Dubai, "
            "NOT collected/recognised revenue)."
        ),
        action_label="Calculating monthly sales order intake",
        input_schema=SalesSummaryInput,
        output_schema=ToolOutput,
        required_permissions=frozenset({Permission.SALES_READ, Permission.COMMERCIAL_READ}),
        access_mode="read",
        business_service="sales.monthly_sales",
        resource_scoping="Requires sales:read AND commercial:read (Admin denied).",
        validation_behaviour="Validates YYYY-MM format and year 2000-2100.",
        audit_behaviour="Audits tool call and permission denials.",
        error_behaviour="Returns validation error on invalid month or denied for Admin.",
        handler=_h_sales_summary,
    ),
    ToolSpec(
        name="list_orders_requiring_attention",
        capability_group="business_intelligence",
        description=(
            "List sales orders that are blocked (on hold), delayed/overdue, or at risk "
            "as of the application business date."
        ),
        action_label="Checking delayed and blocked sales orders",
        input_schema=EmptyInput,
        output_schema=ToolOutput,
        required_permissions=frozenset({Permission.SALES_READ}),
        access_mode="read",
        business_service="sales.orders_requiring_attention",
        resource_scoping="Commercial values filtered by commercial:read.",
        validation_behaviour="Rejects unexpected arguments.",
        audit_behaviour="Audits tool call.",
        error_behaviour="Uses injectable business clock; returns structured error on failure.",
        handler=_h_orders_requiring_attention,
    ),
    # ---- Procurement (6) ----
    ToolSpec(
        name="find_material",
        capability_group="procurement",
        description=(
            "Look up raw material IDs, names, units, costs, and preferred vendors "
            "by ID or partial name."
        ),
        action_label="Looking up raw material",
        input_schema=LookupQueryInput,
        output_schema=ToolOutput,
        required_permissions=frozenset({Permission.CATALOG_READ}),
        access_mode="read",
        business_service="purchasing.resolve, catalog.get_raw_material, catalog.list_raw_materials",
        resource_scoping="Unit cost filtered by commercial:read.",
        validation_behaviour="Query string bounded; returns candidates on ambiguity without guessing.",
        audit_behaviour="Audits tool call.",
        error_behaviour="Returns no_match or ambiguous candidates list cleanly.",
        handler=_h_find_material,
    ),
    ToolSpec(
        name="get_vendor",
        capability_group="procurement",
        description=(
            "Look up vendor ID, status (Active/Inactive), lead time, and BR04 eligibility "
            "by ID or name."
        ),
        action_label="Checking vendor information",
        input_schema=LookupQueryInput,
        output_schema=ToolOutput,
        required_permissions=frozenset({Permission.CATALOG_READ}),
        access_mode="read",
        business_service="purchasing.resolve, catalog.get_vendor, catalog.list_vendors",
        resource_scoping="PO values filtered by commercial:read.",
        validation_behaviour="Query string bounded; returns candidates on ambiguity without guessing.",
        audit_behaviour="Audits tool call.",
        error_behaviour="Returns no_match or ambiguous candidates list cleanly.",
        handler=_h_get_vendor,
    ),
    ToolSpec(
        name="check_material_availability",
        capability_group="procurement",
        description=(
            "Check current stock on hand, reorder level, below-reorder flag, and inbound POs "
            "for a raw material (by ID or name)."
        ),
        action_label="Checking material availability",
        input_schema=MaterialAvailabilityInput,
        output_schema=ToolOutput,
        required_permissions=frozenset({Permission.CATALOG_READ, Permission.INVENTORY_READ}),
        access_mode="read",
        business_service="purchasing.resolve, inventory.material_positions, catalog.get_raw_material",
        resource_scoping="Unit cost filtered by commercial:read.",
        validation_behaviour="Resolves ID or name; returns candidates if ambiguous.",
        audit_behaviour="Audits tool call.",
        error_behaviour="Returns no_match or ambiguous list cleanly.",
        handler=_h_check_material_availability,
    ),
    ToolSpec(
        name="list_sample_emails",
        capability_group="procurement",
        description="List available messages in the local sample mailbox (Outlook simulation).",
        action_label="Listing sample mailbox messages",
        input_schema=EmptyInput,
        output_schema=ToolOutput,
        required_permissions=frozenset({Permission.PR_CREATE}),
        access_mode="read",
        business_service="mailbox.list_sample_emails",
        resource_scoping="Restricted to seed/sample_emails allowlisted directory; requires pr:create.",
        validation_behaviour="Rejects unexpected arguments.",
        audit_behaviour="Audits tool call.",
        error_behaviour="Returns structured list with Outlook simulation label.",
        handler=_h_list_sample_emails,
    ),
    ToolSpec(
        name="extract_purchase_request_from_email",
        capability_group="procurement",
        description=(
            "Extract material, quantity, unit, vendor, priority, missing fields, and "
            "prompt-injection warnings from a sample email ID or pasted email text."
        ),
        action_label="Extracting purchase details from email",
        input_schema=ExtractEmailInput,
        output_schema=ToolOutput,
        required_permissions=frozenset({Permission.PR_CREATE, Permission.CATALOG_READ}),
        access_mode="read",
        business_service=(
            "mailbox.get_sample_email, extraction.extract_purchase_request, purchasing.resolve"
        ),
        resource_scoping=(
            "Validated email_id only (no filesystem paths); requires pr:create and catalog:read."
        ),
        validation_behaviour=(
            "Schema-constrained Ollama extraction with Pydantic validation and 1 bounded retry."
        ),
        audit_behaviour=(
            "Audits assistant.email_extracted with email_id and injection flag (never raw body)."
        ),
        error_behaviour="Returns structured error on invalid email_id, timeout, or invalid JSON.",
        handler=_h_extract_email,
    ),
    ToolSpec(
        name="draft_purchase_request",
        capability_group="procurement",
        description=(
            "Validate and prepare a non-binding purchase request draft using deterministic "
            "pricing, BR04 vendor check, BR06 duplicate check, and BR01-BR03 approval routing. "
            "Does NOT submit; triggers explicit user confirmation."
        ),
        action_label="Preparing validated purchase request draft",
        input_schema=DraftPurchaseRequestInput,
        output_schema=ToolOutput,
        required_permissions=frozenset(
            {Permission.PR_CREATE, Permission.CATALOG_READ, Permission.INVENTORY_READ}
        ),
        access_mode="read",
        business_service="purchasing.resolve, purchasing.preview, drafts.stage_draft",
        resource_scoping="Bound to authenticated user and conversation; Admin denied (no pr:create).",
        validation_behaviour=(
            "Server resolves IDs, checks ambiguity, runs purchasing.preview (no DB commit)."
        ),
        audit_behaviour="Audits assistant.draft_created or assistant.draft_rejected.",
        error_behaviour=(
            "Blocks inactive vendor (BR04), duplicates (BR06), unit mismatch, or ambiguous names."
        ),
        handler=_h_draft_purchase_request,
    ),
    # ---- Operations (6) ----
    ToolSpec(
        name="get_production_orders",
        capability_group="operations",
        description="Retrieve production/manufacturing orders (MO-...) and behind-schedule flags.",
        action_label="Retrieving production orders",
        input_schema=ProductionOrdersInput,
        output_schema=ToolOutput,
        required_permissions=frozenset({Permission.PRODUCTION_READ}),
        access_mode="read",
        business_service="sales.production_status, sales.list_production_orders",
        resource_scoping="Visible to production:read holders.",
        validation_behaviour="Optional status enum validated.",
        audit_behaviour="Audits tool call.",
        error_behaviour="Returns structured error on DB failure.",
        handler=_h_production_orders,
    ),
    ToolSpec(
        name="get_order_status",
        capability_group="operations",
        description=(
            "Look up the status and linked details of a specific order by ID "
            "(SO-..., PO-..., PR-..., or MO-...)."
        ),
        action_label="Checking order status",
        input_schema=OrderStatusInput,
        output_schema=ToolOutput,
        required_permissions=frozenset(),  # delegated per entity prefix inside service
        access_mode="read",
        business_service=(
            "sales.get_sales_order, procurement.get_purchase_order, "
            "procurement.get_purchase_request, sales.get_production_order"
        ),
        resource_scoping=(
            "Delegates to exact service permission and PR row scoping (out-of-scope PRs return 404)."
        ),
        validation_behaviour="Validates prefix and identifier length.",
        audit_behaviour="Audits tool call and any out-of-scope/permission denials.",
        error_behaviour=(
            "Returns not_found for missing or out-of-scope records without existence disclosure."
        ),
        handler=_h_order_status,
    ),
    ToolSpec(
        name="get_purchase_request_status",
        capability_group="operations",
        description=(
            "Look up a specific purchase request (PR-...) or list purchase requests "
            "accessible to the signed-in user."
        ),
        action_label="Checking purchase request status",
        input_schema=PurchaseRequestStatusInput,
        output_schema=ToolOutput,
        required_permissions=frozenset(),  # PR row scoping enforced by service
        access_mode="read",
        business_service="procurement.get_purchase_request, procurement.list_purchase_requests",
        resource_scoping=(
            "Enforces exact PR row scope (own for Employee; assigned/dept for Manager; "
            "all for Finance/Admin with Admin value redaction)."
        ),
        validation_behaviour="Optional pr_id bounded.",
        audit_behaviour="Audits tool call and authz.resource_out_of_scope for unauthorised PR IDs.",
        error_behaviour="Out-of-scope PR returns not_found (404), never leaks existence.",
        handler=_h_purchase_request_status,
    ),
    ToolSpec(
        name="get_inventory_shortages",
        capability_group="operations",
        description=(
            "Identify raw material shortages below reorder level and finished-goods shortfalls "
            "affecting open sales orders."
        ),
        action_label="Checking inventory shortages",
        input_schema=EmptyInput,
        output_schema=ToolOutput,
        required_permissions=frozenset({Permission.INVENTORY_READ}),
        access_mode="read",
        business_service="inventory.low_stock_report, sales.evaluate_orders",
        resource_scoping="Sales shortfall section included only when caller holds sales:read.",
        validation_behaviour="Rejects unexpected arguments.",
        audit_behaviour="Audits tool call.",
        error_behaviour="Returns structured shortage breakdown with TS01 disclosure.",
        handler=_h_inventory_shortages,
    ),
    ToolSpec(
        name="summarise_pending_tasks",
        capability_group="operations",
        description="Derive pending operational tasks scoped to the signed-in user's role and dept.",
        action_label="Reviewing pending operational tasks",
        input_schema=EmptyInput,
        output_schema=ToolOutput,
        required_permissions=frozenset(),  # authenticated; role-scoped inside derive_tasks
        access_mode="read",
        business_service="reports.derive_tasks",
        resource_scoping="Strictly scoped to caller's role, department, and assigned approvals/holds.",
        validation_behaviour="Rejects unexpected arguments.",
        audit_behaviour="Audits tool call.",
        error_behaviour="Returns derived tasks; Finance receivables tasks only for Finance.",
        handler=_h_pending_tasks,
    ),
    ToolSpec(
        name="search_company_documents",
        capability_group="operations",
        description=(
            "Search or list company policy documents in the local policy library "
            "(SharePoint simulation) using full-text search."
        ),
        action_label="Searching company policy library",
        input_schema=DocumentSearchInput,
        output_schema=ToolOutput,
        required_permissions=frozenset({Permission.DOCS_READ}),
        access_mode="read",
        business_service="documents.search_documents, documents.list_documents",
        resource_scoping=(
            "Enforces docs:read and classification filter (FINANCE_RESTRICTED requires finance:read)."
        ),
        validation_behaviour="Query bounded to 200 chars, limit 1-5.",
        audit_behaviour="Audits tool call.",
        error_behaviour=(
            "Treats retrieved text as untrusted data; reports cleanly when no policy matches."
        ),
        handler=_h_search_documents,
    ),
)

TOOL_BY_NAME: dict[str, ToolSpec] = {spec.name: spec for spec in TOOL_SPECS}

FORBIDDEN_TOOL_NAMES = frozenset(
    {
        "approve_purchase_request",
        "reject_purchase_request",
        "decide_approval",
        "submit_purchase_request",
        "create_purchase_order",
        "post_goods_receipt",
        "update_inventory",
        "release_sales_order",
        "review_hold",
        "run_sql",
        "execute_sql",
        "run_shell",
        "read_file",
        "http_request",
        "change_user_role",
    }
)


def specs_for_context(agent_ctx: AuthContext) -> list[ToolSpec]:
    """Role-filtered tool specs for the agent context (improves model behaviour;
    permissions are ALSO re-checked on every execution inside executor and services)."""
    return [spec for spec in TOOL_SPECS if spec.required_permissions.issubset(agent_ctx.permissions)]


def capabilities_for_context(agent_ctx: AuthContext) -> list[CapabilityGroup]:
    seen: list[CapabilityGroup] = []
    for spec in specs_for_context(agent_ctx):
        if spec.capability_group not in seen:
            seen.append(spec.capability_group)
    return seen


def spec_to_out(spec: ToolSpec) -> ToolSpecOut:
    return ToolSpecOut(
        name=spec.name,
        capability_group=spec.capability_group,
        description=spec.description,
        access_mode=spec.access_mode,
        required_permissions=sorted(p.value for p in spec.required_permissions),
        business_service=spec.business_service,
    )


def langchain_tools_for_context(agent_ctx: AuthContext) -> list[StructuredTool]:
    """Build LangChain StructuredTool definitions solely for schema binding to ChatOllama.
    Execution always runs through ``execute_tool`` (never via unconstrained tool callbacks)."""
    tools: list[StructuredTool] = []
    for spec in specs_for_context(agent_ctx):
        tools.append(
            StructuredTool.from_function(
                func=lambda **_kwargs: (
                    ""
                ),  # never executed directly; graph routes to controlled executor
                name=spec.name,
                description=spec.description,
                args_schema=spec.input_schema,
            )
        )
    return tools


def execute_tool(
    rt: ToolRuntime,
    tool_name: str,
    raw_args: dict[str, Any],
) -> tuple[str, bool]:
    """Controlled tool executor.

    Re-checks tool existence, permissions, loop guard, and Pydantic validation,
    executes the bound business service with ``agent_ctx``, audits the call,
    and returns ``(json_str_for_llm, is_error)``.
    """
    started = pytime.perf_counter()
    step_num = len(rt.execution_events) + 1
    spec = TOOL_BY_NAME.get(tool_name)

    def _elapsed_ms() -> int:
        return int((pytime.perf_counter() - started) * 1000)

    if spec is None:
        audit.record(
            rt.db,
            action="assistant.prohibited_tool_attempt",
            outcome="denied",
            actor_employee_id=rt.agent_ctx.employee_id,
            actor_type=rt.agent_ctx.actor_type,
            on_behalf_of_employee_id=rt.human_ctx.employee_id,
            details={"conversation_id": rt.conversation.conversation_id, "tool_name": tool_name},
        )
        rt.db.commit()
        rt.execution_events.append(
            ExecutionEvent(
                step=step_num,
                kind="refusal",
                tool_name=tool_name,
                label=f"Blocked unavailable action ({tool_name})",
                status="denied",
                duration_ms=_elapsed_ms(),
            )
        )
        payload = {
            "error": "TOOL_NOT_AVAILABLE",
            "message": (
                f"Tool {tool_name!r} is not registered or permitted. Financial approvals, "
                "purchase order creation, goods receipts, and hold releases require "
                "authorised human ERP screens."
            ),
        }
        return json.dumps(payload), True

    # Re-verify permissions inside executor (defense in depth on top of tool filtering & service checks).
    missing_perms = spec.required_permissions - rt.agent_ctx.permissions
    if missing_perms:
        rt.permission_denied = True
        first = sorted(p.value for p in missing_perms)[0]
        audit.record(
            rt.db,
            action="authz.permission_denied",
            outcome="denied",
            actor_employee_id=rt.agent_ctx.employee_id,
            actor_type=rt.agent_ctx.actor_type,
            on_behalf_of_employee_id=rt.human_ctx.employee_id,
            details={
                "conversation_id": rt.conversation.conversation_id,
                "permission": first,
                "tool_name": spec.name,
                "capability_group": spec.capability_group,
                "resource": f"tool.{spec.name}",
            },
        )
        rt.db.commit()
        rt.execution_events.append(
            ExecutionEvent(
                step=step_num,
                kind="refusal",
                capability_group=spec.capability_group,
                tool_name=spec.name,
                label=f"Permission denied: {spec.action_label}",
                status="denied",
                duration_ms=_elapsed_ms(),
            )
        )
        rt.tool_results.append(
            ToolResultBlock(
                tool_name=spec.name,
                capability_group=spec.capability_group,
                title=f"Access denied ({spec.name})",
                status="denied",
                summary="You do not have permission to access this information.",
                data={"error": "PERMISSION_DENIED"},
            )
        )
        return json.dumps(
            {
                "error": "PERMISSION_DENIED",
                "message": (
                    "You do not have permission to access this information. "
                    "Do not guess or fabricate figures."
                ),
            }
        ), True

    # Validate arguments strictly with Pydantic (forbids identity/role injection).
    try:
        parsed_args = spec.input_schema.model_validate(raw_args or {})
    except ValidationError as exc:
        rt.invalid_arg_attempts[spec.name] = rt.invalid_arg_attempts.get(spec.name, 0) + 1
        err_summary = "; ".join(
            f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()[:4]
        )
        audit.record(
            rt.db,
            action="assistant.tool_validation_failed",
            outcome="failed",
            actor_employee_id=rt.agent_ctx.employee_id,
            actor_type=rt.agent_ctx.actor_type,
            on_behalf_of_employee_id=rt.human_ctx.employee_id,
            details={
                "conversation_id": rt.conversation.conversation_id,
                "tool_name": spec.name,
                "code": "INVALID_TOOL_ARGUMENTS",
            },
        )
        rt.db.commit()
        rt.execution_events.append(
            ExecutionEvent(
                step=step_num,
                kind="error",
                capability_group=spec.capability_group,
                tool_name=spec.name,
                label=f"Invalid tool arguments for {spec.name}",
                status="error",
                duration_ms=_elapsed_ms(),
            )
        )
        if rt.invalid_arg_attempts[spec.name] >= 2:
            rt.clarification_needed = True
            return json.dumps(
                {
                    "error": "INVALID_TOOL_ARGUMENTS_LIMIT",
                    "message": (
                        f"Invalid arguments ({err_summary}). "
                        "Stop retrying and ask the user to clarify."
                    ),
                }
            ), True
        return json.dumps(
            {
                "error": "INVALID_TOOL_ARGUMENTS",
                "message": (
                    f"Invalid arguments: {err_summary}. "
                    "Correct the arguments or ask the user."
                ),
            }
        ), True

    # Loop detection: prevent repeating identical tool calls within one turn.
    sig = f"{spec.name}:{json.dumps(parsed_args.model_dump(mode='json'), sort_keys=True)}"
    if sig in rt.called_signatures:
        return json.dumps(
            {
                "error": "DUPLICATE_TOOL_CALL",
                "message": (
                    "This exact tool call already executed in this turn. "
                    "Use the previous tool result to answer the user."
                ),
            }
        ), True
    rt.called_signatures.add(sig)
    rt.tool_call_count += 1

    # Execute handler -> business service.
    try:
        outcome = spec.handler(rt, parsed_args)
    except PermissionDenied:
        rt.permission_denied = True
        rt.execution_events.append(
            ExecutionEvent(
                step=step_num,
                kind="refusal",
                capability_group=spec.capability_group,
                tool_name=spec.name,
                label=f"Permission denied: {spec.action_label}",
                status="denied",
                duration_ms=_elapsed_ms(),
            )
        )
        rt.tool_results.append(
            ToolResultBlock(
                tool_name=spec.name,
                capability_group=spec.capability_group,
                title=f"Access denied ({spec.name})",
                status="denied",
                summary="You do not have permission to access this information.",
                data={"error": "PERMISSION_DENIED"},
            )
        )
        return json.dumps(
            {
                "error": "PERMISSION_DENIED",
                "message": "You do not have permission to access this information.",
            }
        ), True
    except NotFound as exc:
        duration = _elapsed_ms()
        audit.record(
            rt.db,
            action="assistant.tool_called",
            outcome="failed",
            actor_employee_id=rt.agent_ctx.employee_id,
            actor_type=rt.agent_ctx.actor_type,
            on_behalf_of_employee_id=rt.human_ctx.employee_id,
            details={
                "conversation_id": rt.conversation.conversation_id,
                "tool_name": spec.name,
                "capability_group": spec.capability_group,
                "code": "NOT_FOUND",
                "duration_ms": duration,
            },
        )
        rt.db.commit()
        rt.execution_events.append(
            ExecutionEvent(
                step=step_num,
                kind="tool_call",
                capability_group=spec.capability_group,
                tool_name=spec.name,
                label=f"{spec.action_label} (not found)",
                status="error",
                duration_ms=duration,
            )
        )
        return json.dumps({"error": "NOT_FOUND", "message": exc.message}), True
    except AppError as exc:
        duration = _elapsed_ms()
        audit.record(
            rt.db,
            action="assistant.tool_failed",
            outcome="failed",
            actor_employee_id=rt.agent_ctx.employee_id,
            actor_type=rt.agent_ctx.actor_type,
            on_behalf_of_employee_id=rt.human_ctx.employee_id,
            details={
                "conversation_id": rt.conversation.conversation_id,
                "tool_name": spec.name,
                "capability_group": spec.capability_group,
                "code": exc.code,
                "duration_ms": duration,
            },
        )
        rt.db.commit()
        if exc.status_code in (503, 504):
            raise
        rt.execution_events.append(
            ExecutionEvent(
                step=step_num,
                kind="error",
                capability_group=spec.capability_group,
                tool_name=spec.name,
                label=f"{spec.action_label} ({exc.code})",
                status="error",
                duration_ms=duration,
            )
        )
        return json.dumps({"error": exc.code, "message": exc.message}), True
    except Exception as exc:
        rt.db.rollback()
        duration = _elapsed_ms()
        try:
            audit.record(
                rt.db,
                action="assistant.tool_failed",
                outcome="failed",
                actor_employee_id=rt.agent_ctx.employee_id,
                actor_type=rt.agent_ctx.actor_type,
                on_behalf_of_employee_id=rt.human_ctx.employee_id,
                details={
                    "conversation_id": rt.conversation.conversation_id,
                    "tool_name": spec.name,
                    "capability_group": spec.capability_group,
                    "error_type": type(exc).__name__,
                    "duration_ms": duration,
                },
            )
            rt.db.commit()
        except Exception:
            rt.db.rollback()
        rt.execution_events.append(
            ExecutionEvent(
                step=step_num,
                kind="error",
                capability_group=spec.capability_group,
                tool_name=spec.name,
                label=f"{spec.action_label} failed",
                status="error",
                duration_ms=duration,
            )
        )
        rt.tool_results.append(
            ToolResultBlock(
                tool_name=spec.name,
                capability_group=spec.capability_group,
                title=f"Tool error ({spec.name})",
                status="error",
                summary=(
                    "The business service encountered a temporary error. "
                    "Please retry or use the ERP screen directly."
                ),
                data={"error": "TOOL_EXECUTION_ERROR"},
            )
        )
        return json.dumps(
            {
                "error": "TOOL_EXECUTION_ERROR",
                "message": (
                    "The business service failed to execute. "
                    "Report this cleanly to the user without inventing data."
                ),
            }
        ), True

    duration = _elapsed_ms()
    rt.used_permissions.update(outcome.required_permissions_used)
    rt.add_refs(outcome.record_refs)
    rt.add_policy_refs(outcome.policy_refs)
    if outcome.clarification_needed:
        rt.clarification_needed = True

    rt.tool_results.append(
        ToolResultBlock(
            tool_name=spec.name,
            capability_group=spec.capability_group,
            title=outcome.title,
            status="ok",
            summary=outcome.summary,
            data=outcome.data,
            record_refs=outcome.record_refs,
            disclosures=outcome.disclosures,
            integration_label=outcome.integration_label,
        )
    )
    rt.execution_events.append(
        ExecutionEvent(
            step=step_num,
            kind="validation" if spec.name == "draft_purchase_request" else "tool_call",
            capability_group=spec.capability_group,
            tool_name=spec.name,
            label=spec.action_label,
            status="awaiting_confirmation"
            if (spec.name == "draft_purchase_request" and rt.staged_draft)
            else "ok",
            duration_ms=duration,
        )
    )

    audit.record(
        rt.db,
        action="assistant.tool_called",
        outcome="success",
        actor_employee_id=rt.agent_ctx.employee_id,
        actor_type=rt.agent_ctx.actor_type,
        on_behalf_of_employee_id=rt.human_ctx.employee_id,
        entity_type=outcome.entity_type,
        entity_id=outcome.entity_id,
        details={
            "conversation_id": rt.conversation.conversation_id,
            "tool_name": spec.name,
            "capability_group": spec.capability_group,
            "duration_ms": duration,
        },
    )
    rt.db.commit()

    return json.dumps(outcome.llm_payload, default=str), False
