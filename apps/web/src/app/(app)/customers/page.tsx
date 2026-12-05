import { Suspense } from "react";
import { DataTable, ResultCount } from "@/components/data-table";
import { FilterBar, pickParams } from "@/components/filter-bar";
import { ApiErrorState, EntityLink, PageHeader, Restricted, StatusBadge, TableSkeleton } from "@/components/ui";
import type { PageCustomerOut } from "@/lib/api-types.gen";
import type { SearchParams } from "@/lib/page";
import { apiGet, qs } from "@/lib/server-api";

export const metadata = { title: "Customers" };

export default function CustomersPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Customers" description="Customer master data. A customer On Hold blocks release of its orders without an authorised review (BR07)." />
      <Suspense fallback={<TableSkeleton />}>
        <Content searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Content({ searchParams }: { searchParams: SearchParams }) {
  const v = pickParams(await searchParams, ["q", "status"]);
  const res = await apiGet<PageCustomerOut>(`/api/customers${qs({ q: v.q, status: v.status, limit: 200 })}`);
  if (!res.ok) return <ApiErrorState result={res} />;
  const page = res.data;
  return (
    <>
      <FilterBar action="/customers" values={v} search="ID or name" selects={[{ name: "status", label: "Status", options: ["Active", "On Hold", "Inactive"].map((s) => ({ value: s, label: s })) }]} />
      <ResultCount shown={page.items.length} total={page.total} restricted={page.restricted_fields} />
      <DataTable
        caption="Customers"
        rows={page.items}
        rowKey={(c) => c.customer_id}
        empty="No customers match."
        columns={[
          { header: "Customer", cell: (c) => <EntityLink href={`/customers/${c.customer_id}`}>{c.customer_id}</EntityLink> },
          { header: "Name", cell: (c) => c.name },
          { header: "Country", cell: (c) => c.country ?? "—" },
          { header: "Contact", cell: (c) => <>{c.contact_name ?? "—"}<p className="text-xs text-muted">{c.email}</p></> },
          { header: "Payment terms", cell: (c) => c.payment_terms ?? <Restricted /> },
          { header: "Status", cell: (c) => <StatusBadge status={c.status} /> },
        ]}
      />
    </>
  );
}
