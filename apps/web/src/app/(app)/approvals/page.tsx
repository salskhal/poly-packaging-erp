import { Suspense } from "react";
import { DataTable } from "@/components/data-table";
import { ApiErrorState, DateText, EntityLink, Money, Notice, PageHeader, Qty, TableSkeleton } from "@/components/ui";
import type { AssignedApproval } from "@/lib/api-types.gen";
import { titleCase } from "@/lib/format";
import { apiGet } from "@/lib/server-api";

export const metadata = { title: "Approvals" };

export default function ApprovalsPage() {
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Approvals assigned to me" description="Pending approval steps where you are the assigned approver." />
      <Notice tone="gray">Read-only in this release: approve and reject are delivered in M3, with eligibility re-checked at decision time.</Notice>
      <div className="mt-4">
        <Suspense fallback={<TableSkeleton />}>
          <Content />
        </Suspense>
      </div>
    </div>
  );
}

async function Content() {
  const res = await apiGet<AssignedApproval[]>("/api/approvals/assigned");
  if (!res.ok) return <ApiErrorState result={res} />;
  return (
    <DataTable
      caption="Assigned approvals"
      rows={res.data}
      rowKey={(a) => `${a.pr_id}-${a.sequence}`}
      empty="Nothing is waiting for your approval."
      columns={[
        { header: "Request", cell: (a) => <EntityLink href={`/purchase-requests/${a.pr_id}`}>{a.pr_id}</EntityLink> },
        { header: "Stage", cell: (a) => titleCase(a.approval_level) },
        { header: "Requester", cell: (a) => a.request.requester.name },
        { header: "Material", cell: (a) => `${a.request.material.id} · ${a.request.material.name}` },
        { header: "Quantity", align: "right", cell: (a) => <Qty value={a.request.quantity} unit={a.request.unit} /> },
        { header: "Value", align: "right", cell: (a) => <Money value={a.request.total_value_aed} /> },
        { header: "Requested", cell: (a) => <DateText value={a.request.request_date} /> },
        { header: "Note", className: "max-w-sm text-xs text-muted", cell: (a) => a.eligibility_note },
      ]}
    />
  );
}
