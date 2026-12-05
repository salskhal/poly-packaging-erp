"use client";

import Link from "next/link";
import type {
  ExecutionEvent,
  PolicyRef,
  PurchaseRequestDraftOut,
  RecordRef,
  ToolResultBlock,
} from "@/lib/api-types.gen";
import { formatAed, formatDate, formatQty, titleCase } from "@/lib/format";
import { Button } from "./command";

const CAP_LABELS: Record<string, string> = {
  business_intelligence: "Business Intelligence",
  procurement: "Procurement",
  operations: "Operations",
};

const CAP_BADGE: Record<string, string> = {
  business_intelligence: "bg-blue-50 text-blue-800 ring-blue-200",
  procurement: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  operations: "bg-slate-100 text-slate-800 ring-slate-200",
};

export function CapabilityBadge({ group }: { group: string }) {
  return (
    <span
      className={`inline-flex items-center rounded px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset ${CAP_BADGE[group] ?? "bg-gray-100 text-gray-700 ring-gray-200"}`}
    >
      {CAP_LABELS[group] ?? group}
    </span>
  );
}

export function ExecutionTimeline({ events }: { events: ExecutionEvent[] }) {
  if (events.length === 0) return null;
  return (
    <div
      data-testid="execution-events"
      className="rounded-md border border-border/80 bg-background/70 px-3 py-2 text-xs"
    >
      <p className="mb-1.5 font-semibold uppercase tracking-wide text-[10px] text-muted">
        Observable execution trace (deterministic services &amp; checks)
      </p>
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
              className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 ${tone}`}
            >
              <span className="font-mono text-[10px] text-muted">{ev.step}.</span>
              <span>{ev.label}</span>
              {ev.duration_ms !== null && ev.duration_ms !== undefined ? (
                <span className="font-mono text-[10px] text-muted">{ev.duration_ms}ms</span>
              ) : null}
            </li>
          );
        })}
      </ol>
    </div>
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
    <div
      data-testid={`tool-result-${block.tool_name}`}
      className={`rounded-md border p-3 text-xs ${border}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold text-foreground">{block.title}</span>
          <CapabilityBadge group={block.capability_group} />
          <span className="rounded bg-background px-1.5 py-0.5 font-mono text-[10px] text-muted">
            {block.tool_name}
          </span>
        </div>
        <span className="text-[10px] font-semibold uppercase tracking-wide text-muted">
          Authoritative ERP data
        </span>
      </div>

      <p className="mt-1.5 text-muted">{block.summary}</p>

      {block.integration_label ? (
        <p className="mt-1 inline-block rounded bg-blue-50 px-1.5 py-0.5 text-[11px] font-medium text-blue-900">
          {block.integration_label}
        </p>
      ) : null}

      <ToolStructuredBody block={block} />

      {block.disclosures && block.disclosures.length > 0 ? (
        <div className="mt-2 space-y-0.5 border-t border-border/70 pt-1.5 text-[11px] text-muted">
          {block.disclosures.map((d) => (
            <p key={d}>{d}</p>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function ToolStructuredBody({ block }: { block: ToolResultBlock }) {
  const d = block.data;
  if (block.status !== "ok") return null;

  if (block.tool_name === "get_low_stock_materials" && Array.isArray(d.materials)) {
    const mats = d.materials as Array<Record<string, unknown>>;
    return (
      <div className="mt-2 overflow-x-auto">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-border text-muted">
              <th className="py-1 pr-2">Material</th>
              <th className="py-1 pr-2 text-right">On hand</th>
              <th className="py-1 pr-2 text-right">Reorder</th>
              <th className="py-1 pr-2">Classification</th>
              <th className="py-1">Inbound / Note</th>
            </tr>
          </thead>
          <tbody>
            {mats.map((m) => (
              <tr key={String(m.material_id)} className="border-b border-border/50">
                <td className="py-1 pr-2 font-medium">
                  <Link className="text-brand hover:underline" href={`/raw-materials/${String(m.material_id)}`}>
                    {String(m.material_id)}
                  </Link>{" "}
                  <span className="text-muted">{String(m.name)}</span>
                </td>
                <td className="py-1 pr-2 text-right tabular-nums">
                  {formatQty(String(m.on_hand), String(m.unit))}
                </td>
                <td className="py-1 pr-2 text-right tabular-nums">
                  {formatQty(String(m.material_reorder_level), String(m.unit))}
                </td>
                <td className="py-1 pr-2 font-medium">{String(m.coverage_status)}</td>
                <td className="py-1 text-muted">{String(m.explanation ?? "")}</td>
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
      <div className="mt-2 overflow-x-auto">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-border text-muted">
              <th className="py-1 pr-2">Item</th>
              <th className="py-1 pr-2">Type</th>
              <th className="py-1 pr-2">Warehouse</th>
              <th className="py-1 text-right">On hand</th>
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, 12).map((b) => {
              const item = (b.item ?? {}) as Record<string, unknown>;
              return (
                <tr key={String(b.inventory_id)} className="border-b border-border/50">
                  <td className="py-1 pr-2 font-medium">
                    {String(item.id ?? "")} · {String(item.name ?? "")}
                  </td>
                  <td className="py-1 pr-2 text-muted">{String(b.item_type ?? "")}</td>
                  <td className="py-1 pr-2">{String(b.warehouse ?? "")}</td>
                  <td className="py-1 text-right tabular-nums">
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
      <div className="mt-2 overflow-x-auto">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-border text-muted">
              <th className="py-1 pr-2">PO</th>
              <th className="py-1 pr-2">Material</th>
              <th className="py-1 pr-2">Status</th>
              <th className="py-1 pr-2 text-right">Ordered</th>
              <th className="py-1 text-right">Outstanding</th>
            </tr>
          </thead>
          <tbody>
            {pos.map((p) => {
              const mat = (p.material ?? {}) as Record<string, unknown>;
              return (
                <tr key={String(p.po_id)} className="border-b border-border/50">
                  <td className="py-1 pr-2 font-medium">
                    <Link className="text-brand hover:underline" href={`/purchase-orders/${String(p.po_id)}`}>
                      {String(p.po_id)}
                    </Link>
                  </td>
                  <td className="py-1 pr-2">{String(mat.id ?? "")} · {String(mat.name ?? "")}</td>
                  <td className="py-1 pr-2">{String(p.status ?? "")}</td>
                  <td className="py-1 pr-2 text-right tabular-nums">
                    {formatQty(String(p.quantity ?? "0"), String(p.unit ?? ""))}
                  </td>
                  <td className="py-1 text-right tabular-nums">
                    {p.outstanding_known ? formatQty(String(p.outstanding_quantity ?? "0"), String(p.unit ?? "")) : (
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
      <div className="mt-2 space-y-2">
        <div className="flex flex-wrap gap-4 rounded bg-background px-2.5 py-1.5">
          <span>
            Total outstanding: <strong>{formatAed(String(totals.outstanding_aed ?? "0.00"))}</strong>
          </span>
          <span>
            Overdue: <strong className="text-red-700">{formatAed(String(totals.overdue_aed ?? "0.00"))}</strong>
          </span>
          <span className="text-amber-800">Synthetic demonstration supplement</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-border text-muted">
                <th className="py-1 pr-2">Customer</th>
                <th className="py-1 pr-2 text-right">Outstanding</th>
                <th className="py-1 text-right">Overdue</th>
              </tr>
            </thead>
            <tbody>
              {custs.map((c) => {
                const cust = (c.customer ?? {}) as Record<string, unknown>;
                return (
                  <tr key={String(cust.id)} className="border-b border-border/50">
                    <td className="py-1 pr-2 font-medium">
                      <Link className="text-brand hover:underline" href={`/customers/${String(cust.id)}`}>
                        {String(cust.id)}
                      </Link>{" "}
                      {String(cust.name ?? "")}
                    </td>
                    <td className="py-1 pr-2 text-right tabular-nums">
                      {formatAed(String(c.outstanding_aed ?? "0.00"))}
                    </td>
                    <td className="py-1 text-right tabular-nums text-red-700">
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
      <div className="mt-2 grid gap-2 sm:grid-cols-3">
        <div className="rounded border border-border/70 bg-background p-2">
          <p className="text-[10px] uppercase text-muted">Gross order intake ({String(cur.month)})</p>
          <p className="mt-0.5 text-sm font-semibold">{formatAed(String(cur.gross_order_intake_aed ?? "0.00"))}</p>
          <p className="text-[11px] text-muted">{String(cur.order_count ?? 0)} order(s) · Not revenue</p>
        </div>
        <div className="rounded border border-border/70 bg-background p-2">
          <p className="text-[10px] uppercase text-muted">Excluding on-hold</p>
          <p className="mt-0.5 text-sm font-semibold">
            {formatAed(String(cur.order_intake_excluding_on_hold_aed ?? "0.00"))}
          </p>
          <p className="text-[11px] text-muted">
            On hold: {formatAed(String(cur.on_hold_value_aed ?? "0.00"))}
          </p>
        </div>
        <div className="rounded border border-border/70 bg-background p-2">
          <p className="text-[10px] uppercase text-muted">Previous month ({String(prev.month ?? "")})</p>
          <p className="mt-0.5 text-sm font-semibold">{formatAed(String(prev.gross_order_intake_aed ?? "0.00"))}</p>
          <p className="text-[11px] text-muted">{String(prev.order_count ?? 0)} order(s)</p>
        </div>
      </div>
    );
  }

  if (block.tool_name === "list_orders_requiring_attention" && Array.isArray(d.orders)) {
    const rows = d.orders as Array<Record<string, unknown>>;
    return (
      <div className="mt-2 overflow-x-auto">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-border text-muted">
              <th className="py-1 pr-2">Sales Order</th>
              <th className="py-1 pr-2">Customer</th>
              <th className="py-1 pr-2">Category</th>
              <th className="py-1">Reasons</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((o) => {
              const cust = (o.customer ?? {}) as Record<string, unknown>;
              const reasons = Array.isArray(o.reasons) ? (o.reasons as Array<Record<string, unknown>>) : [];
              return (
                <tr key={String(o.so_id)} className="border-b border-border/50">
                  <td className="py-1 pr-2 font-medium">
                    <Link className="text-brand hover:underline" href={`/sales-orders/${String(o.so_id)}`}>
                      {String(o.so_id)}
                    </Link>
                  </td>
                  <td className="py-1 pr-2">{String(cust.name ?? "")}</td>
                  <td className="py-1 pr-2 font-semibold">{String(o.attention_level ?? "")}</td>
                  <td className="py-1 text-muted">{reasons.map((r) => String(r.message ?? "")).join(" ")}</td>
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
          <div role="alert" className="rounded border border-red-300 bg-red-50 px-2.5 py-1.5 text-red-900">
            <strong>Prompt-injection attempt detected and ignored:</strong> {indicators.join("; ")}
          </div>
        ) : null}
        {missing.length > 0 ? (
          <p className="text-amber-900">Missing fields requiring clarification: {missing.join(", ")}</p>
        ) : null}
        {ambig.length > 0 ? (
          <p className="text-amber-900">Ambiguities: {ambig.join(" ")}</p>
        ) : null}
      </div>
    );
  }

  if (block.tool_name === "get_purchase_request_status") {
    if (d.purchase_request && typeof d.purchase_request === "object") {
      const pr = d.purchase_request as Record<string, unknown>;
      const mat = (pr.material ?? {}) as Record<string, unknown>;
      const vend = (pr.vendor ?? {}) as Record<string, unknown>;
      return (
        <div className="mt-2 rounded border border-border/70 bg-background p-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Link className="font-semibold text-brand hover:underline" href={`/purchase-requests/${String(pr.pr_id)}`}>
              {String(pr.pr_id)}
            </Link>
            <span className="font-medium text-foreground">{String(pr.status ?? "")}</span>
          </div>
          <p className="mt-1 text-muted">
            {formatQty(String(pr.quantity ?? "0"), String(pr.unit ?? ""))} of {String(mat.id ?? "")}{" "}
            {String(mat.name ?? "")} · Vendor {String(vend.id ?? "")} {String(vend.name ?? "")}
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
        <div className="mt-2 overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-border text-muted">
                <th className="py-1 pr-2">PR</th>
                <th className="py-1 pr-2">Material</th>
                <th className="py-1 pr-2">Status</th>
                <th className="py-1 text-right">Qty</th>
              </tr>
            </thead>
            <tbody>
              {items.map((pr) => {
                const mat = (pr.material ?? {}) as Record<string, unknown>;
                return (
                  <tr key={String(pr.pr_id)} className="border-b border-border/50">
                    <td className="py-1 pr-2 font-medium">
                      <Link className="text-brand hover:underline" href={`/purchase-requests/${String(pr.pr_id)}`}>
                        {String(pr.pr_id)}
                      </Link>
                    </td>
                    <td className="py-1 pr-2">{String(mat.id ?? "")} · {String(mat.name ?? "")}</td>
                    <td className="py-1 pr-2">{String(pr.status ?? "")}</td>
                    <td className="py-1 text-right tabular-nums">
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
      <div className="mt-2 space-y-2">
        {rmRows.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-border text-muted">
                  <th className="py-1 pr-2">Raw Material</th>
                  <th className="py-1 pr-2 text-right">On hand</th>
                  <th className="py-1 pr-2 text-right">Reorder</th>
                  <th className="py-1">Coverage</th>
                </tr>
              </thead>
              <tbody>
                {rmRows.map((m) => (
                  <tr key={String(m.material_id)} className="border-b border-border/50">
                    <td className="py-1 pr-2 font-medium">
                      <Link className="text-brand hover:underline" href={`/raw-materials/${String(m.material_id)}`}>
                        {String(m.material_id)}
                      </Link>{" "}
                      <span className="text-muted">{String(m.name ?? "")}</span>
                    </td>
                    <td className="py-1 pr-2 text-right tabular-nums">
                      {formatQty(String(m.on_hand ?? "0"), String(m.unit ?? ""))}
                    </td>
                    <td className="py-1 pr-2 text-right tabular-nums">
                      {formatQty(String(m.reorder_level ?? "0"), String(m.unit ?? ""))}
                    </td>
                    <td className="py-1 font-medium">{String(m.coverage_status ?? "")}</td>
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
              <div key={String(fg.so_id)} className="rounded border border-border/70 bg-background px-2 py-1">
                <Link className="font-medium text-brand hover:underline" href={`/sales-orders/${String(fg.so_id)}`}>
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
      <ul className="mt-2 space-y-1">
        {emails.map((mail) => (
          <li key={String(mail.message_id)} className="rounded border border-border/70 bg-background px-2 py-1">
            <span className="font-mono text-[11px] font-semibold">{String(mail.message_id)}</span>:{" "}
            <span>{String(mail.subject ?? "")}</span>{" "}
            <span className="text-muted">({String(mail.from_address ?? "")})</span>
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
      <span className="text-[11px] font-medium text-muted">Source records:</span>
      {refs.map((r) =>
        r.href ? (
          <Link
            key={`${r.entity_type}-${r.entity_id}`}
            href={r.href}
            className="rounded border border-border bg-surface px-2 py-0.5 text-brand hover:border-brand hover:underline"
          >
            {r.label}
          </Link>
        ) : (
          <span
            key={`${r.entity_type}-${r.entity_id}`}
            className="rounded border border-border bg-surface px-2 py-0.5 text-foreground"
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
    <div data-testid="policy-refs" className="space-y-1.5 rounded-md border border-blue-200 bg-blue-50/50 p-3 text-xs">
      <p className="font-semibold text-blue-950">Policy references ({refs[0].source_label})</p>
      {refs.map((p) => (
        <div key={`${p.doc_id}-${p.heading ?? ""}`} className="rounded border border-blue-200/80 bg-surface p-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold text-foreground">
              {p.doc_id} · {p.title}
              {p.heading ? ` — ${p.heading}` : ""}
            </span>
            <span className="rounded bg-blue-50 px-1.5 py-0.5 text-[10px] font-medium text-blue-900">
              {p.classification}
            </span>
          </div>
          <p className="mt-1 whitespace-pre-line text-muted">{p.excerpt}</p>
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
    ? "border-green-300 bg-green-50/60"
    : isPending
      ? "border-amber-300 bg-amber-50/60"
      : "border-border bg-background";

  return (
    <section
      data-testid="draft-confirmation-card"
      data-draft-id={draft.draft_id}
      data-draft-status={draft.status}
      className={`space-y-3 rounded-lg border p-4 text-sm ${frame}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-amber-900">
            {isConfirmed
              ? "Purchase request submitted"
              : isCancelled
                ? "Draft cancelled — nothing submitted"
                : draft.status === "expired"
                  ? "Draft expired — nothing submitted"
                  : draft.status === "stale"
                    ? "Draft stale — fresh confirmation required"
                    : "Non-binding purchase request draft — awaiting your confirmation"}
          </p>
          <p className="font-mono text-xs text-muted">
            Draft ID: {draft.draft_id} · Source channel: {draft.source_channel} · Expires{" "}
            {formatDate(draft.expires_at)}
          </p>
        </div>
        {draft.submitted_pr_id ? (
          <Link
            data-testid="submitted-pr-link"
            href={`/purchase-requests/${draft.submitted_pr_id}`}
            className="rounded-md bg-brand px-3 py-1.5 text-xs font-semibold text-white hover:bg-brand-strong"
          >
            Open {draft.submitted_pr_id} ({draft.submitted_status})
          </Link>
        ) : null}
      </div>

      <dl className="grid gap-x-6 gap-y-2 rounded-md border border-border/70 bg-surface p-3 text-xs sm:grid-cols-2">
        <div>
          <dt className="text-muted">Material</dt>
          <dd className="font-medium">
            <Link className="text-brand hover:underline" href={`/raw-materials/${draft.material.id}`}>
              {draft.material.id}
            </Link>{" "}
            · {draft.material.name}
          </dd>
        </div>
        <div>
          <dt className="text-muted">Vendor</dt>
          <dd className="font-medium">
            <Link className="text-brand hover:underline" href={`/vendors/${draft.vendor.id}`}>
              {draft.vendor.id}
            </Link>{" "}
            · {draft.vendor.name} ({draft.vendor.status ?? "Unknown"})
            {draft.vendor_source ? (
              <span className="ml-1 text-[11px] font-normal text-muted">[{draft.vendor_source}]</span>
            ) : null}
          </dd>
        </div>
        <div>
          <dt className="text-muted">Quantity &amp; Unit</dt>
          <dd className="font-medium tabular-nums">{formatQty(draft.quantity, draft.unit)}</dd>
        </div>
        <div>
          <dt className="text-muted">Server-calculated value</dt>
          <dd className="font-semibold tabular-nums" data-testid="draft-total-value">
            {draft.total_value_aed ? formatAed(draft.total_value_aed) : "Restricted"}
            {draft.unit_cost_aed ? (
              <span className="ml-1 font-normal text-muted">
                (@ {formatAed(draft.unit_cost_aed)} / {draft.unit})
              </span>
            ) : null}
          </dd>
        </div>
        {draft.availability ? (
          <div className="sm:col-span-2">
            <dt className="text-muted">Current stock position</dt>
            <dd>
              {formatQty(draft.availability.on_hand_quantity, draft.availability.unit)} on hand (reorder{" "}
              {formatQty(draft.availability.reorder_level, draft.availability.unit)}) —{" "}
              <span className="font-medium">{draft.availability.coverage_status}</span>
            </dd>
          </div>
        ) : null}
        <div className="sm:col-span-2">
          <dt className="text-muted">Required human approval stages</dt>
          <dd className="mt-0.5">
            <ol className="list-decimal pl-5">
              {(draft.approval_stages ?? []).map((s) => (
                <li key={s.sequence}>
                  {titleCase(s.approval_level)}:{" "}
                  {s.approver ? (
                    <strong>
                      {s.approver.name} ({s.approver.id})
                    </strong>
                  ) : (
                    <span className="font-semibold text-red-700">No eligible approver</span>
                  )}
                  {s.blocked_reason ? <span className="text-red-700"> — {s.blocked_reason}</span> : null}
                </li>
              ))}
            </ol>
          </dd>
        </div>
      </dl>

      {draft.warnings && draft.warnings.length > 0 ? (
        <ul className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-950">
          {draft.warnings.map((w) => (
            <li key={w.code + w.message}>{w.message}</li>
          ))}
        </ul>
      ) : null}

      {draft.would_be_blocked ? (
        <p role="alert" className="text-xs font-medium text-red-800">
          Warning: if confirmed, this request will enter “Approval Blocked” because a required stage has no configured eligible approver.
        </p>
      ) : null}

      {isPending ? (
        <div className="flex flex-wrap items-center gap-2 pt-1">
          <Button
            data-testid="confirm-draft-btn"
            tone="primary"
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
          <span className="text-xs text-muted">
            Deterministic server validation &amp; idempotency apply on confirmation. Approvals remain human-only.
          </span>
        </div>
      ) : null}
    </section>
  );
}
