import { Suspense } from "react";
import { DataTable, ResultCount } from "@/components/data-table";
import { FilterBar, pickParams } from "@/components/filter-bar";
import { ApiErrorState, EntityLink, PageHeader, StatusBadge, TableSkeleton } from "@/components/ui";
import type { PageVendorOut } from "@/lib/api-types.gen";
import type { SearchParams } from "@/lib/page";
import { apiGet, qs } from "@/lib/server-api";

export const metadata = { title: "Vendors" };

export default function VendorsPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Vendors" description="Supplier master data. Purchase requests to an inactive vendor are blocked (BR04)." />
      <Suspense fallback={<TableSkeleton />}>
        <Content searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Content({ searchParams }: { searchParams: SearchParams }) {
  const v = pickParams(await searchParams, ["q", "status"]);
  const res = await apiGet<PageVendorOut>(`/api/vendors${qs({ q: v.q, status: v.status, limit: 200 })}`);
  if (!res.ok) return <ApiErrorState result={res} />;
  return (
    <>
      <FilterBar action="/vendors" values={v} search="ID, name or category" selects={[{ name: "status", label: "Status", options: ["Active", "Inactive"].map((s) => ({ value: s, label: s })) }]} />
      <ResultCount shown={res.data.items.length} total={res.data.total} />
      <DataTable
        caption="Vendors"
        rows={res.data.items}
        rowKey={(x) => x.vendor_id}
        empty="No vendors match."
        columns={[
          { header: "Vendor", cell: (x) => <EntityLink href={`/vendors/${x.vendor_id}`}>{x.vendor_id}</EntityLink> },
          { header: "Name", cell: (x) => x.name },
          { header: "Category", cell: (x) => x.category ?? "—" },
          { header: "Country", cell: (x) => x.country ?? "—" },
          { header: "Lead time", align: "right", cell: (x) => (x.lead_time_days === null ? "—" : `${x.lead_time_days} days`) },
          { header: "Status", cell: (x) => <StatusBadge status={x.status} /> },
        ]}
      />
    </>
  );
}
