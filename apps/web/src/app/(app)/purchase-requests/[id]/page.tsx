import { Suspense } from "react";
import { DataTable } from "@/components/data-table";
import { RequestActions } from "@/components/request-actions";
import { ApiErrorState, DateText, EntityLink, KeyValues, Money, Notice, PageHeader, Qty, Restricted, Section, StatusBadge, TableSkeleton } from "@/components/ui";
import type { PurchaseRequestDetail } from "@/lib/api-types.gen";
import { formatDateTime, titleCase } from "@/lib/format";
import type { IdParams } from "@/lib/page";
import { apiGet } from "@/lib/server-api";

export const metadata = { title: "Purchase request" };

export default function PurchaseRequestPage({ params }: { params: IdParams }) {
  return (
    <div className="mx-auto max-w-5xl">
      <Suspense fallback={<TableSkeleton />}>
        <Content params={params} />
      </Suspense>
    </div>
  );
}

async function Content({ params }: { params: IdParams }) {
  const { id } = await params;
  const res = await apiGet<PurchaseRequestDetail>(`/api/purchase-requests/${encodeURIComponent(id)}`);
  if (!res.ok) return <><PageHeader title={`Purchase request ${id}`} /><ApiErrorState result={res} /></>;
  const r = res.data;
  return (
    <div className="space-y-5">
      <PageHeader title={`Purchase request ${r.pr_id}`} description={<><StatusBadge status={r.status} /> <span className="ml-2">Source: {r.record_source} · channel {r.source_channel}</span></>} />
      {r.record_source !== "application" && r.is_open ? (
        <Notice tone="gray">Imported in-flight request: before any approval, its recorded history, required stages and the approver&apos;s current eligibility are validated. Earlier decisions are not replayed.</Notice>
      ) : null}
      {r.status === "Approval Blocked" ? (
        <Notice tone="amber" title="Approval is blocked">
          <p>{r.status_reason ?? "No eligible approver is available for a required stage."}</p>
          <p className="mt-1 text-xs">No purchase order can be created. An administrator must correct the approver configuration; the requester then cancels this request and submits a new one. An identical request is accepted only once 24 hours have passed since this one was submitted (BR06).</p>
        </Notice>
      ) : r.status_reason ? (
        <Notice tone="gray">{r.status_reason}</Notice>
      ) : null}
      {r.actions.approval_blockers.length > 0 && r.actions.decidable_step_id === null ? (
        <Notice tone="amber" title="This request cannot currently be approved">
          {r.actions.approval_blockers.map((b) => <p key={b.code + b.message}>{b.message}</p>)}
        </Notice>
      ) : null}
      <RequestActions prId={r.pr_id} version={r.version} actions={r.actions} />
      <Section title="Request">
        <KeyValues
          items={[
            ["Requester", `${r.requester.name} (${r.requester.id}, ${r.requester_department})`],
            ["Material", <EntityLink key="m" href={`/raw-materials/${r.material.id}`}>{r.material.id} · {r.material.name}</EntityLink>],
            ["Vendor", <span key="v"><EntityLink href={`/vendors/${r.vendor.id}`}>{r.vendor.id} · {r.vendor.name}</EntityLink> {r.vendor.status !== "Active" ? <StatusBadge status={r.vendor.status ?? ""} /> : null}</span>],
            ["Quantity", <Qty key="q" value={r.quantity} unit={r.unit} />],
            ["Unit cost", r.unit_cost_aed === null && r.total_value_aed !== null ? <span key="u" className="text-xs text-muted">Not recorded in source</span> : <Money key="u" value={r.unit_cost_aed} />],
            ["Total value", <Money key="t" value={r.total_value_aed} />],
            ["Request date", <DateText key="d" value={r.request_date} />],
            ["Priority", r.priority],
            ["Purchase order", r.purchase_order_id ? <EntityLink key="po" href={`/purchase-orders/${r.purchase_order_id}`}>{r.purchase_order_id}</EntityLink> : "None yet"],
            ["Notes", r.restricted_fields.includes("notes") ? <Restricted key="n" /> : (r.notes ?? "—")],
          ]}
        />
      </Section>
      <Section title="Approval steps" description="Stages are decided in order.">
        <DataTable
          rows={r.approval_steps}
          rowKey={(s) => String(s.sequence)}
          empty="No approval steps recorded."
          columns={[
            { header: "#", cell: (s) => s.sequence },
            { header: "Stage", cell: (s) => titleCase(s.approval_level) },
            { header: "Approver", cell: (s) => (s.approver ? `${s.approver.name} (${s.approver.id})` : "—") },
            { header: "Status", cell: (s) => <StatusBadge status={s.status} /> },
            { header: "Decided", cell: (s) => (s.decided_at ? formatDateTime(s.decided_at) : s.source_decision_date ? <DateText value={s.source_decision_date} /> : "—") },
            { header: "Comment", cell: (s) => s.blocked_reason ?? (r.restricted_fields.includes("approval_steps.comment") ? <Restricted /> : (s.comment ?? "—")) },
          ]}
        />
      </Section>
    </div>
  );
}
