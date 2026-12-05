"use client";

import { useState } from "react";
import Link from "next/link";
import {
  Activity,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  Database,
  ExternalLink,
  FileWarning,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import type {
  ExecutionEvent,
  PolicyRef,
  PurchaseRequestDraftOut,
  RecordRef,
  ToolResultBlock,
} from "@/lib/api-types.gen";
import { formatAed, formatDate, formatQty, titleCase } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Button } from "./command";
import { Badge } from "./ui/badge";
import { Card } from "./ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "./ui/collapsible";

const CAP_LABELS: Record<string, string> = {
  business_intelligence: "Business Intelligence",
  procurement: "Procurement",
  operations: "Operations",
};

const CAP_VARIANT: Record<string, "info" | "success" | "secondary"> = {
  business_intelligence: "info",
  procurement: "success",
  operations: "secondary",
};

export function CapabilityBadge({ group }: { group: string }) {
  return (
    <Badge variant={CAP_VARIANT[group] ?? "secondary"} className="text-[11px] font-medium">
      {CAP_LABELS[group] ?? group}
    </Badge>
  );
}

export function ExecutionTimeline({ events }: { events: ExecutionEvent[] }) {
  const [open, setOpen] = useState(true);
  if (events.length === 0) return null;
  const totalMs = events.reduce((acc, ev) => acc + (ev.duration_ms ?? 0), 0);

  return (
    <Collapsible
      open={open}
      onOpenChange={setOpen}
      data-testid="execution-events"
      className="rounded-lg border border-border/80 bg-muted-bg/40 text-xs"
    >
      <CollapsibleTrigger className="flex w-full cursor-pointer items-center justify-between gap-2 px-3 py-2 text-left transition-colors hover:bg-muted-bg/70 rounded-lg">
        <span className="inline-flex items-center gap-1.5 font-semibold uppercase tracking-wider text-[10px] text-muted-foreground">
          <Activity className="size-3.5 text-brand" />
          Execution trace · {events.length} step{events.length === 1 ? "" : "s"}
          {totalMs > 0 ? ` (${totalMs}ms)` : ""}
        </span>
        <ChevronDown
          className={cn(
            "size-3.5 text-muted-foreground transition-transform duration-150",
            open ? "rotate-180" : "rotate-0",
          )}
        />
      </CollapsibleTrigger>
      <CollapsibleContent className="border-t border-border/60 px-3 py-2">
        <ol className="flex flex-wrap gap-1.5">
          {events.map((ev) => {
            const tone =
              ev.status === "denied"
                ? "border-amber-300 bg-amber-50 text-amber-900"
                : ev.status === "error"
                  ? "border-red-300 bg-red-50 text-red-800"
                  : ev.status === "awaiting_confirmation"
                    ? "border-blue-300 bg-blue-50 text-blue-900"
                    : "border-border bg-surface text-foreground";
            return (
              <li
                key={`${ev.step}-${ev.label}`}
                className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 ${tone}`}
              >
                <span className="font-mono text-[10px] text-muted-foreground">{ev.step}.</span>
                <span>{ev.label}</span>
                {ev.duration_ms !== null && ev.duration_ms !== undefined ? (
                  <span className="font-mono text-[10px] text-muted-foreground">
                    {ev.duration_ms}ms
                  </span>
                ) : null}
              </li>
            );
          })}
        </ol>
      </CollapsibleContent>
    </Collapsible>
  );
}

export function ToolResultCard({ block }: { block: ToolResultBlock }) {
  const border =
    block.status === "denied"
      ? "border-amber-300 bg-amber-50/70"
      : block.status === "error"
        ? "border-red-300 bg-red-50/60"
        : "border-border bg-surface";

  return (
    <Card
      data-testid={`tool-result-${block.tool_name}`}
      className={cn("p-3.5 text-xs shadow-none", border)}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold text-foreground">{block.title}</span>
          <CapabilityBadge group={block.capability_group} />
          <span className="rounded bg-muted-bg px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
            {block.tool_name}
          </span>
        </div>
        <span className="inline-flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
          <Database className="size-3" />
          Authoritative ERP data
        </span>
      </div>

      <p className="mt-1.5 text-muted-foreground">{block.summary}</p>

      {block.integration_label ? (
        <Badge variant="info" className="mt-1.5 text-[11px]">
          {block.integration_label}
        </Badge>
      ) : null}

      <ToolStructuredBody block={block} />

      {block.disclosures && block.disclosures.length > 0 ? (
        <div className="mt-2.5 space-y-0.5 border-t border-border/70 pt-2 text-[11px] text-muted-foreground">
          {block.disclosures.map((d) => (
            <p key={d}>{d}</p>
          ))}
        </div>
      ) : null}
    </Card>
  );
}

function ToolStructuredBody({ block }: { block: ToolResultBlock }) {
  const d = block.data;
  if (block.status !== "ok") return null;

  if (block.tool_name === "get_low_stock_materials" && Array.isArray(d.materials)) {
    const mats = d.materials as Array<Record<string, unknown>>;
    return (
      <div className="mt-2.5 overflow-x-auto rounded-md border border-border/70">
        <table className="w-full border-collapse text-left text-xs">
          <thead className="bg-muted-bg/60">
            <tr className="border-b border-border text-muted-foreground">
              <th className="px-2.5 py-1.5">Material</th>
              <th className="px-2.5 py-1.5 text-right">On hand</th>
              <th className="px-2.5 py-1.5 text-right">Reorder</th>
              <th className="px-2.5 py-1.5">Classification</th>
              <th className="px-2.5 py-1.5">Inbound / Note</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border/60">
            {mats.map((m) => (
              <tr key={String(m.material_id)} className="hover:bg-accent/25">
                <td className="px-2.5 py-1.5 font-medium">
                  <Link
                    className="text-brand hover:underline"
                    href={`/raw-materials/${String(m.material_id)}`}
                  >
                    {String(m.material_id)}
                  </Link>{" "}
                  <span className="text-muted-foreground">{String(m.name)}</span>
                </td>
                <td className="px-2.5 py-1.5 text-right tabular-nums">
                  {formatQty(String(m.on_hand), String(m.unit))}
                </td>
                <td className="px-2.5 py-1.5 text-right tabular-nums">
                  {formatQty(String(m.material_reorder_level), String(m.unit))}
                </td>
                <td className="px-2.5 py-1.5 font-medium">{String(m.coverage_status)}</td>
                <td className="px-2.5 py-1.5 text-muted-foreground">
                  {String(m.explanation ?? "")}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  if (block.tool_name === "get_inventory_summary" && Array.isArray(d.balances)) {
    const rows = d.balances as Array<Record<string, unknown>>;
    return (
      <div className="mt-2.5 overflow-x-auto rounded-md border border-border/70">
        <table className="w-full border-collapse text-left text-xs">
          <thead className="bg-muted-bg/60">
            <tr className="border-b border-border text-muted-foreground">
              <th className="px-2.5 py-1.5">Item</th>
              <th className="px-2.5 py-1.5">Type</th>
              <th className="px-2.5 py-1.5">Warehouse</th>
              <th className="px-2.5 py-1.5 text-right">On hand</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border/60">
            {rows.slice(0, 12).map((b) => {
              const item = (b.item ?? {}) as Record<string, unknown>;
              return (
                <tr key={String(b.inventory_id)} className="hover:bg-accent/25">
                  <td className="px-2.5 py-1.5 font-medium">
                    {String(item.id ?? "")} · {String(item.name ?? "")}
                  </td>
                  <td className="px-2.5 py-1.5 text-muted-foreground">
                    {String(b.item_type ?? "")}
                  </td>
                  <td className="px-2.5 py-1.5">{String(b.warehouse ?? "")}</td>
                  <td className="px-2.5 py-1.5 text-right tabular-nums">
                    {formatQty(String(b.on_hand_qty ?? "0"), String(b.unit ?? ""))}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    );
  }

  if (block.tool_name === "list_open_purchase_orders" && Array.isArray(d.orders)) {
    const pos = d.orders as Array<Record<string, unknown>>;
    return (
      <div className="mt-2.5 overflow-x-auto rounded-md border border-border/70">
        <table className="w-full border-collapse text-left text-xs">
          <thead className="bg-muted-bg/60">
            <tr className="border-b border-border text-muted-foreground">
              <th className="px-2.5 py-1.5">PO</th>
              <th className="px-2.5 py-1.5">Material</th>
              <th className="px-2.5 py-1.5">Status</th>
              <th className="px-2.5 py-1.5 text-right">Ordered</th>
              <th className="px-2.5 py-1.5 text-right">Outstanding</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border/60">
            {pos.map((p) => {
              const mat = (p.material ?? {}) as Record<string, unknown>;
              return (
                <tr key={String(p.po_id)} className="hover:bg-accent/25">
                  <td className="px-2.5 py-1.5 font-medium">
                    <Link
                      className="text-brand hover:underline"
                      href={`/purchase-orders/${String(p.po_id)}`}
                    >
                      {String(p.po_id)}
                    </Link>
                  </td>
                  <td className="px-2.5 py-1.5">
                    {String(mat.id ?? "")} · {String(mat.name ?? "")}
                  </td>
                  <td className="px-2.5 py-1.5">{String(p.status ?? "")}</td>
                  <td className="px-2.5 py-1.5 text-right tabular-nums">
                    {formatQty(String(p.quantity ?? "0"), String(p.unit ?? ""))}
                  </td>
                  <td className="px-2.5 py-1.5 text-right tabular-nums">
                    {p.outstanding_known ? (
                      formatQty(String(p.outstanding_quantity ?? "0"), String(p.unit ?? ""))
                    ) : (
                      <span className="font-medium text-amber-800">Unknown (D9)</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    );
  }

  if (block.tool_name === "get_outstanding_receivables" && Array.isArray(d.customers)) {
    const custs = d.customers as Array<Record<string, unknown>>;
    const totals = (d.totals ?? {}) as Record<string, unknown>;
    return (
      <div className="mt-2.5 space-y-2">
        <div className="flex flex-wrap gap-4 rounded-md bg-muted-bg/60 px-3 py-2">
          <span>
            Total outstanding: <strong>{formatAed(String(totals.outstanding_aed ?? "0.00"))}</strong>
          </span>
          <span>
            Overdue:{" "}
            <strong className="text-red-700">{formatAed(String(totals.overdue_aed ?? "0.00"))}</strong>
          </span>
          <Badge variant="warning" className="text-[10px]">
            Synthetic demonstration supplement
          </Badge>
        </div>
        <div className="overflow-x-auto rounded-md border border-border/70">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="bg-muted-bg/60">
              <tr className="border-b border-border text-muted-foreground">
                <th className="px-2.5 py-1.5">Customer</th>
                <th className="px-2.5 py-1.5 text-right">Outstanding</th>
                <th className="px-2.5 py-1.5 text-right">Overdue</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60">
              {custs.map((c) => {
                const cust = (c.customer ?? {}) as Record<string, unknown>;
                return (
                  <tr key={String(cust.id)} className="hover:bg-accent/25">
                    <td className="px-2.5 py-1.5 font-medium">
                      <Link
                        className="text-brand hover:underline"
                        href={`/customers/${String(cust.id)}`}
                      >
                        {String(cust.id)}
                      </Link>{" "}
                      {String(cust.name ?? "")}
                    </td>
                    <td className="px-2.5 py-1.5 text-right tabular-nums">
                      {formatAed(String(c.outstanding_aed ?? "0.00"))}
                    </td>
                    <td className="px-2.5 py-1.5 text-right tabular-nums text-red-700">
                      {formatAed(String(c.overdue_aed ?? "0.00"))}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    );
  }

  if (block.tool_name === "get_sales_summary" && d.current && typeof d.current === "object") {
    const cur = d.current as Record<string, unknown>;
    const prev = (d.previous ?? {}) as Record<string, unknown>;
    return (
      <div className="mt-2.5 grid gap-2 sm:grid-cols-3">
        <div className="rounded-lg border border-border/80 bg-muted-bg/40 p-2.5">
          <p className="text-[10px] font-semibold uppercase text-muted-foreground">
            Gross order intake ({String(cur.month)})
          </p>
          <p className="mt-0.5 text-sm font-bold tabular-nums">
            {formatAed(String(cur.gross_order_intake_aed ?? "0.00"))}
          </p>
          <p className="text-[11px] text-muted-foreground">
            {String(cur.order_count ?? 0)} order(s) · Not revenue
          </p>
        </div>
        <div className="rounded-lg border border-border/80 bg-muted-bg/40 p-2.5">
          <p className="text-[10px] font-semibold uppercase text-muted-foreground">
            Excluding on-hold
          </p>
          <p className="mt-0.5 text-sm font-bold tabular-nums">
            {formatAed(String(cur.order_intake_excluding_on_hold_aed ?? "0.00"))}
          </p>
          <p className="text-[11px] text-muted-foreground">
            On hold: {formatAed(String(cur.on_hold_value_aed ?? "0.00"))}
          </p>
        </div>
        <div className="rounded-lg border border-border/80 bg-muted-bg/40 p-2.5">
          <p className="text-[10px] font-semibold uppercase text-muted-foreground">
            Previous month ({String(prev.month ?? "")})
          </p>
          <p className="mt-0.5 text-sm font-bold tabular-nums">
            {formatAed(String(prev.gross_order_intake_aed ?? "0.00"))}
          </p>
          <p className="text-[11px] text-muted-foreground">
            {String(prev.order_count ?? 0)} order(s)
          </p>
        </div>
      </div>
    );
  }

  if (block.tool_name === "list_orders_requiring_attention" && Array.isArray(d.orders)) {
    const rows = d.orders as Array<Record<string, unknown>>;
    return (
      <div className="mt-2.5 overflow-x-auto rounded-md border border-border/70">
        <table className="w-full border-collapse text-left text-xs">
          <thead className="bg-muted-bg/60">
            <tr className="border-b border-border text-muted-foreground">
              <th className="px-2.5 py-1.5">Sales Order</th>
              <th className="px-2.5 py-1.5">Customer</th>
              <th className="px-2.5 py-1.5">Category</th>
              <th className="px-2.5 py-1.5">Reasons</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border/60">
            {rows.map((o) => {
              const cust = (o.customer ?? {}) as Record<string, unknown>;
              const reasons = Array.isArray(o.reasons)
                ? (o.reasons as Array<Record<string, unknown>>)
                : [];
              return (
                <tr key={String(o.so_id)} className="hover:bg-accent/25">
                  <td className="px-2.5 py-1.5 font-medium">
                    <Link
                      className="text-brand hover:underline"
                      href={`/sales-orders/${String(o.so_id)}`}
                    >
                      {String(o.so_id)}
                    </Link>
                  </td>
                  <td className="px-2.5 py-1.5">{String(cust.name ?? "")}</td>
                  <td className="px-2.5 py-1.5 font-semibold">{String(o.attention_level ?? "")}</td>
                  <td className="px-2.5 py-1.5 text-muted-foreground">
                    {reasons.map((r) => String(r.message ?? "")).join(" ")}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    );
  }

  if (block.tool_name === "extract_purchase_request_from_email") {
    const inj = Boolean(d.prompt_injection_detected);
    const indicators = Array.isArray(d.prompt_injection_indicators)
      ? (d.prompt_injection_indicators as string[])
      : [];
    const missing = Array.isArray(d.missing_fields) ? (d.missing_fields as string[]) : [];
    const ambig = Array.isArray(d.ambiguities) ? (d.ambiguities as string[]) : [];
    return (
      <div className="mt-2 space-y-1.5">
        {inj ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-red-900"
          >
            <ShieldAlert className="mt-0.5 size-4 shrink-0" />
            <div>
              <strong>Prompt-injection attempt detected and ignored:</strong>{" "}
              {indicators.join("; ")}
            </div>
          </div>
        ) : null}
        {missing.length > 0 ? (
          <p className="text-amber-900">
            Missing fields requiring clarification: {missing.join(", ")}
          </p>
        ) : null}
        {ambig.length > 0 ? <p className="text-amber-900">Ambiguities: {ambig.join(" ")}</p> : null}
      </div>
    );
  }

  if (block.tool_name === "get_purchase_request_status") {
    if (d.purchase_request && typeof d.purchase_request === "object") {
      const pr = d.purchase_request as Record<string, unknown>;
      const mat = (pr.material ?? {}) as Record<string, unknown>;
      const vend = (pr.vendor ?? {}) as Record<string, unknown>;
      return (
        <div className="mt-2 rounded-lg border border-border/70 bg-muted-bg/40 p-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Link
              className="font-semibold text-brand hover:underline"
              href={`/purchase-requests/${String(pr.pr_id)}`}
            >
              {String(pr.pr_id)}
            </Link>
            <Badge variant="secondary">{String(pr.status ?? "")}</Badge>
          </div>
          <p className="mt-1 text-muted-foreground">
            {formatQty(String(pr.quantity ?? "0"), String(pr.unit ?? ""))} of{" "}
            {String(mat.id ?? "")} {String(mat.name ?? "")} · Vendor {String(vend.id ?? "")}{" "}
            {String(vend.name ?? "")}
            {pr.total_value_aed !== null && pr.total_value_aed !== undefined
              ? ` · ${formatAed(String(pr.total_value_aed))}`
              : ""}
          </p>
        </div>
      );
    }
    if (Array.isArray(d.items)) {
      const items = d.items as Array<Record<string, unknown>>;
      return (
        <div className="mt-2.5 overflow-x-auto rounded-md border border-border/70">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="bg-muted-bg/60">
              <tr className="border-b border-border text-muted-foreground">
                <th className="px-2.5 py-1.5">PR</th>
                <th className="px-2.5 py-1.5">Material</th>
                <th className="px-2.5 py-1.5">Status</th>
                <th className="px-2.5 py-1.5 text-right">Qty</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60">
              {items.map((pr) => {
                const mat = (pr.material ?? {}) as Record<string, unknown>;
                return (
                  <tr key={String(pr.pr_id)} className="hover:bg-accent/25">
                    <td className="px-2.5 py-1.5 font-medium">
                      <Link
                        className="text-brand hover:underline"
                        href={`/purchase-requests/${String(pr.pr_id)}`}
                      >
                        {String(pr.pr_id)}
                      </Link>
                    </td>
                    <td className="px-2.5 py-1.5">
                      {String(mat.id ?? "")} · {String(mat.name ?? "")}
                    </td>
                    <td className="px-2.5 py-1.5">{String(pr.status ?? "")}</td>
                    <td className="px-2.5 py-1.5 text-right tabular-nums">
                      {formatQty(String(pr.quantity ?? "0"), String(pr.unit ?? ""))}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      );
    }
  }

  if (block.tool_name === "get_inventory_shortages") {
    const rmRows = Array.isArray(d.raw_material_shortages)
      ? (d.raw_material_shortages as Array<Record<string, unknown>>)
      : [];
    const fgRows = Array.isArray(d.finished_goods_shortfalls)
      ? (d.finished_goods_shortfalls as Array<Record<string, unknown>>)
      : [];
    return (
      <div className="mt-2.5 space-y-2">
        {rmRows.length > 0 ? (
          <div className="overflow-x-auto rounded-md border border-border/70">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="bg-muted-bg/60">
                <tr className="border-b border-border text-muted-foreground">
                  <th className="px-2.5 py-1.5">Raw Material</th>
                  <th className="px-2.5 py-1.5 text-right">On hand</th>
                  <th className="px-2.5 py-1.5 text-right">Reorder</th>
                  <th className="px-2.5 py-1.5">Coverage</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/60">
                {rmRows.map((m) => (
                  <tr key={String(m.material_id)} className="hover:bg-accent/25">
                    <td className="px-2.5 py-1.5 font-medium">
                      <Link
                        className="text-brand hover:underline"
                        href={`/raw-materials/${String(m.material_id)}`}
                      >
                        {String(m.material_id)}
                      </Link>{" "}
                      <span className="text-muted-foreground">{String(m.name ?? "")}</span>
                    </td>
                    <td className="px-2.5 py-1.5 text-right tabular-nums">
                      {formatQty(String(m.on_hand ?? "0"), String(m.unit ?? ""))}
                    </td>
                    <td className="px-2.5 py-1.5 text-right tabular-nums">
                      {formatQty(String(m.reorder_level ?? "0"), String(m.unit ?? ""))}
                    </td>
                    <td className="px-2.5 py-1.5 font-medium">{String(m.coverage_status ?? "")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
        {fgRows.length > 0 ? (
          <div className="space-y-1">
            <p className="font-semibold text-foreground">Finished-goods shortfalls</p>
            {fgRows.map((fg) => (
              <div
                key={String(fg.so_id)}
                className="rounded-md border border-border/70 bg-muted-bg/40 px-2.5 py-1.5"
              >
                <Link
                  className="font-medium text-brand hover:underline"
                  href={`/sales-orders/${String(fg.so_id)}`}
                >
                  {String(fg.so_id)}
                </Link>{" "}
                · {String(fg.sku ?? "")} {String(fg.product_name ?? "")} (ordered{" "}
                {formatQty(String(fg.ordered_quantity ?? "0"), String(fg.unit ?? ""))})
              </div>
            ))}
          </div>
        ) : null}
      </div>
    );
  }

  if (block.tool_name === "list_sample_emails" && Array.isArray(d.emails)) {
    const emails = d.emails as Array<Record<string, unknown>>;
    return (
      <ul className="mt-2 space-y-1.5">
        {emails.map((mail) => (
          <li
            key={String(mail.message_id)}
            className="rounded-md border border-border/70 bg-muted-bg/40 px-2.5 py-1.5"
          >
            <span className="font-mono text-[11px] font-semibold">{String(mail.message_id)}</span>:{" "}
            <span>{String(mail.subject ?? "")}</span>{" "}
            <span className="text-muted-foreground">({String(mail.from_address ?? "")})</span>
          </li>
        ))}
      </ul>
    );
  }

  return null;
}

export function RecordRefChips({ refs }: { refs: RecordRef[] }) {
  if (refs.length === 0) return null;
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs">
      <span className="text-[11px] font-medium text-muted-foreground">Source records:</span>
      {refs.map((r) =>
        r.href ? (
          <Link
            key={`${r.entity_type}-${r.entity_id}`}
            href={r.href}
            className="inline-flex items-center gap-1 rounded-md border border-border bg-surface px-2 py-0.5 text-brand transition-colors hover:border-brand/50 hover:bg-accent/50"
          >
            <span>{r.label}</span>
            <ExternalLink className="size-3 opacity-70" />
          </Link>
        ) : (
          <span
            key={`${r.entity_type}-${r.entity_id}`}
            className="rounded-md border border-border bg-surface px-2 py-0.5 text-foreground"
          >
            {r.label}
          </span>
        ),
      )}
    </div>
  );
}

export function PolicyRefList({ refs }: { refs: PolicyRef[] }) {
  if (refs.length === 0) return null;
  return (
    <div
      data-testid="policy-refs"
      className="space-y-2 rounded-lg border border-blue-200 bg-blue-50/40 p-3 text-xs"
    >
      <p className="inline-flex items-center gap-1.5 font-semibold text-blue-950">
        <BookOpen className="size-3.5" />
        Policy references ({refs[0].source_label})
      </p>
      {refs.map((p) => (
        <div
          key={`${p.doc_id}-${p.heading ?? ""}`}
          className="rounded-md border border-blue-200/80 bg-surface p-2.5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold text-foreground">
              {p.doc_id} · {p.title}
              {p.heading ? ` — ${p.heading}` : ""}
            </span>
            <Badge variant="info" className="text-[10px]">
              {p.classification}
            </Badge>
          </div>
          <p className="mt-1 whitespace-pre-line text-muted-foreground">{p.excerpt}</p>
        </div>
      ))}
    </div>
  );
}

export function DraftConfirmationCard({
  draft,
  pending,
  onConfirm,
  onCancel,
}: {
  draft: PurchaseRequestDraftOut;
  pending: boolean;
  onConfirm: (draftId: string) => void;
  onCancel: (draftId: string) => void;
}) {
  const isPending = draft.status === "pending_confirmation" && draft.can_confirm;
  const isConfirmed = draft.status === "confirmed";
  const isCancelled = draft.status === "cancelled";

  const frame = isConfirmed
    ? "border-emerald-300 bg-emerald-50/60"
    : isPending
      ? "border-brand/40 bg-blue-50/40"
      : "border-border bg-muted-bg/50";

  return (
    <Card
      data-testid="draft-confirmation-card"
      data-draft-id={draft.draft_id}
      data-draft-status={draft.status}
      className={cn("p-4 text-xs shadow-xs", frame)}
    >
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-border/80 pb-2.5">
        <div>
          <p className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
            {isConfirmed ? (
              <CheckCircle2 className="size-4 text-emerald-700" />
            ) : isCancelled ? (
              <XCircle className="size-4 text-muted-foreground" />
            ) : (
              <FileWarning className="size-4 text-brand" />
            )}
            <span>
              {isConfirmed
                ? `Purchase request submitted (${draft.submitted_pr_id})`
                : isCancelled
                  ? "Purchase request draft cancelled"
                  : "Non-binding purchase request draft — awaiting confirmation"}
            </span>
          </p>
          <p className="mt-0.5 font-mono text-[11px] text-muted-foreground">
            Draft {draft.draft_id} · channel: {draft.source_channel} · expires{" "}
            {formatDate(draft.expires_at)}
          </p>
        </div>
        <Badge
          variant={isConfirmed ? "success" : isPending ? "info" : "muted"}
          className="text-[11px] font-semibold"
        >
          {titleCase(draft.status.replaceAll("_", " "))}
        </Badge>
      </div>

      <dl className="mt-3 grid gap-2 sm:grid-cols-2">
        <div>
          <dt className="text-[11px] uppercase tracking-wide text-muted-foreground">Material</dt>
          <dd className="mt-0.5 font-medium text-foreground">
            <Link className="text-brand hover:underline" href={`/raw-materials/${draft.material.id}`}>
              {draft.material.id}
            </Link>{" "}
            · {draft.material.name}
          </dd>
        </div>
        <div>
          <dt className="text-[11px] uppercase tracking-wide text-muted-foreground">Vendor</dt>
          <dd className="mt-0.5 font-medium text-foreground">
            <Link className="text-brand hover:underline" href={`/vendors/${draft.vendor.id}`}>
              {draft.vendor.id}
            </Link>{" "}
            · {draft.vendor.name}{" "}
            <span className="text-muted-foreground">({draft.vendor.status ?? "Active"})</span>
          </dd>
        </div>
        <div>
          <dt className="text-[11px] uppercase tracking-wide text-muted-foreground">
            Quantity &amp; Priority
          </dt>
          <dd className="mt-0.5 font-medium text-foreground tabular-nums">
            {formatQty(draft.quantity, draft.unit)} · {draft.priority} priority
          </dd>
        </div>
        <div>
          <dt className="text-[11px] uppercase tracking-wide text-muted-foreground">
            Server-calculated value
          </dt>
          <dd className="mt-0.5 font-semibold text-foreground tabular-nums">
            {draft.total_value_aed ? formatAed(draft.total_value_aed) : "Restricted"}
            {draft.unit_cost_aed ? (
              <span className="ml-1 font-normal text-muted-foreground">
                ({formatAed(draft.unit_cost_aed)} / {draft.unit})
              </span>
            ) : null}
          </dd>
        </div>
      </dl>

      {draft.availability ? (
        <p className="mt-2.5 rounded-md border border-border/70 bg-surface px-2.5 py-1.5 text-muted-foreground">
          <strong className="text-foreground">Stock availability:</strong>{" "}
          {draft.availability.explanation}
        </p>
      ) : null}

      <div className="mt-3">
        <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
          Required human approval stages ({(draft.approval_stages ?? []).length})
        </p>
        <ol className="mt-1.5 flex flex-wrap gap-2">
          {(draft.approval_stages ?? []).map((s) => (
            <li
              key={`${s.sequence}-${s.approval_level}`}
              className={cn(
                "rounded-md border px-2.5 py-1",
                s.approver
                  ? "border-border bg-surface text-foreground"
                  : "border-red-300 bg-red-50 text-red-900",
              )}
            >
              <strong>Stage {s.sequence}:</strong>{" "}
              {titleCase(s.approval_level.replaceAll("_", " "))} —{" "}
              {s.approver ? (
                <span>
                  {s.approver.name} ({s.approver.id})
                </span>
              ) : (
                <span className="font-semibold">No eligible approver (will be Approval Blocked)</span>
              )}
            </li>
          ))}
        </ol>
      </div>

      {draft.notes ? (
        <p className="mt-2 text-muted-foreground">
          <strong className="text-foreground">Notes:</strong> {draft.notes}
        </p>
      ) : null}

      {draft.disclosures && draft.disclosures.length > 0 ? (
        <ul className="mt-2.5 list-disc space-y-0.5 pl-4 text-[11px] text-muted-foreground">
          {draft.disclosures.map((d) => (
            <li key={d}>{d}</li>
          ))}
        </ul>
      ) : null}

      {isConfirmed && draft.submitted_pr_id ? (
        <div className="mt-3 flex flex-wrap items-center gap-3 border-t border-emerald-200 pt-2.5">
          <Link
            data-testid="submitted-pr-link"
            href={`/purchase-requests/${draft.submitted_pr_id}`}
            className="inline-flex items-center gap-1 rounded-md bg-emerald-700 px-3 py-1.5 font-semibold text-white hover:bg-emerald-800"
          >
            Open {draft.submitted_pr_id}
            <ExternalLink className="size-3.5" />
          </Link>
          <span className="text-emerald-900">
            Status: <strong>{draft.submitted_status}</strong> (human approval now required in ERP
            portal)
          </span>
        </div>
      ) : null}

      {isPending ? (
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-border/80 pt-3">
          <Button
            data-testid="confirm-draft-btn"
            disabled={pending}
            onClick={() => onConfirm(draft.draft_id)}
          >
            {pending ? "Submitting…" : "Confirm and submit purchase request"}
          </Button>
          <Button
            data-testid="cancel-draft-btn"
            tone="secondary"
            disabled={pending}
            onClick={() => onCancel(draft.draft_id)}
          >
            Cancel draft
          </Button>
          <span className="text-[11px] text-muted-foreground">
            Submitting creates the PR only; financial approvals stay human-only.
          </span>
        </div>
      ) : null}
    </Card>
  );
}
