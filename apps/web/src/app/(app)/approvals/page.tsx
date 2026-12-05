import { Suspense } from "react";
import { DataTable } from "@/components/data-table";
import { ApiErrorState, DateText, EntityLink, Money, PageHeader, Qty, TableSkeleton } from "@/components/ui";
import type { AssignedApproval } from "@/lib/api-types.gen";
import { titleCase } from "@/lib/format";
import { apiGet } from "@/lib/server-api";

export const metadata = { title: "Approvals" };

export default function ApprovalsPage() {
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Approvals assigned to me" description="Pending approval steps where you are the assigned approver." />
      <Suspense fallback={<TableSkeleton />}>
        <Content />
      </Suspense>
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
      rowKey={(a) => String(a.step_id)}
      empty="Nothing is waiting for your approval."
      columns={[
        { header: "Request", cell: (a) => <EntityLink href={`/purchase-requests/${a.pr_id}`}>{a.pr_id}</EntityLink> },
        { header: "Stage", cell: (a) => titleCase(a.approval_level) },
        { header: "Requester", cell: (a) => a.request.requester.name },
        { header: "Material", cell: (a) => `${a.request.material.id} · ${a.request.material.name}` },
        { header: "Quantity", align: "right", cell: (a) => <Qty value={a.request.quantity} unit={a.request.unit} /> },
        { header: "Value", align: "right", cell: (a) => <Money value={a.request.total_value_aed} /> },
        { header: "Requested", cell: (a) => <DateText value={a.request.request_date} /> },
        {
          header: "Note",
          className: "max-w-sm text-xs text-muted",
          cell: (a) => (
            <>
              {a.eligibility_note}
              {a.approval_blockers.map((b) => <p key={b.code + b.message} className="mt-1 font-medium text-amber-800">{b.message}</p>)}
            </>
          ),
        },
        { header: "Decision", cell: (a) => <EntityLink href={`/purchase-requests/${a.pr_id}`}>Review and decide</EntityLink> },
      ]}
    />
  );
}
