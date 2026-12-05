import Link from "next/link";
import { Suspense } from "react";
import { DataTable, ResultCount } from "@/components/data-table";
import { FilterBar, pickParams } from "@/components/filter-bar";
import { ApiErrorState, DateText, EntityLink, Money, PageHeader, Qty, StatusBadge, TableSkeleton } from "@/components/ui";
import type { PagePurchaseRequestOut } from "@/lib/api-types.gen";
import type { SearchParams } from "@/lib/page";
import { apiGet, getCurrentUser, qs } from "@/lib/server-api";

export const metadata = { title: "Purchase requests" };

const BASIS: Record<string, string> = {
  owner: "Your request",
  assigned_approver: "Assigned to you",
  department_approver: "Department approver",
  read_all: "Organisation-wide access",
};

export default function PurchaseRequestsPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title="Purchase requests" description="The server returns only the requests your role, ownership or approval assignment allows." />
      <Suspense fallback={<TableSkeleton />}>
        <Content searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Content({ searchParams }: { searchParams: SearchParams }) {
  const v = pickParams(await searchParams, ["open_only", "mine"]);
  const [user, res] = await Promise.all([
    getCurrentUser(),
    apiGet<PagePurchaseRequestOut>(`/api/purchase-requests${qs({ open_only: v.open_only === "true", mine: v.mine === "true", limit: 200 })}`),
  ]);
  if (!res.ok) return <ApiErrorState result={res} />;
  const page = res.data;
  return (
    <>
      {user.permissions.includes("pr:create") ? (
        <div className="mb-3 flex justify-end">
          <Link href="/purchase-requests/new" className="rounded-md bg-brand px-3 py-1.5 text-sm font-semibold text-white hover:bg-brand-strong">
            New purchase request
          </Link>
        </div>
      ) : null}
      <FilterBar action="/purchase-requests" values={v} toggles={[{ name: "open_only", label: "Open only" }, { name: "mine", label: "Raised by me" }]} />
      <ResultCount shown={page.items.length} total={page.total} restricted={page.restricted_fields} />
      <DataTable
        caption="Purchase requests"
        rows={page.items}
        rowKey={(r) => r.pr_id}
        empty="There are no purchase requests you can see."
        columns={[
          { header: "Request", cell: (r) => <EntityLink href={`/purchase-requests/${r.pr_id}`}>{r.pr_id}</EntityLink> },
          { header: "Date", cell: (r) => <DateText value={r.request_date} /> },
          { header: "Requester", cell: (r) => <>{r.requester.name}<p className="text-xs text-muted">{r.requester.id} · {r.requester_department}</p></> },
          { header: "Material", cell: (r) => <>{r.material.id}<p className="text-xs text-muted">{r.material.name}</p></> },
          { header: "Vendor", cell: (r) => <>{r.vendor.name}{r.vendor.status !== "Active" ? <p><StatusBadge status={r.vendor.status ?? ""} /></p> : null}</> },
          { header: "Quantity", align: "right", cell: (r) => <Qty value={r.quantity} unit={r.unit} /> },
          { header: "Value", align: "right", cell: (r) => <Money value={r.total_value_aed} /> },
          { header: "Status", cell: (r) => <StatusBadge status={r.status} /> },
          { header: "Waiting for", cell: (r) => (r.current_approver ? <>{r.current_approver.name}<p className="text-xs text-muted">{r.current_stage?.replaceAll("_", " ").toLowerCase()}</p></> : "—") },
          { header: "Why you see it", cell: (r) => <span className="text-xs text-muted">{r.access_basis.map((b) => BASIS[b] ?? b).join(", ")}</span> },
        ]}
      />
    </>
  );
}
