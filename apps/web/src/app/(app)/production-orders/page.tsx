import { Suspense } from "react";
import { DataTable, ResultCount } from "@/components/data-table";
import { FilterBar, pickParams } from "@/components/filter-bar";
import { ApiErrorState, DateText, EntityLink, PageHeader, Qty, StatusBadge, TableSkeleton } from "@/components/ui";
import type { PageProductionOrderOut } from "@/lib/api-types.gen";
import type { SearchParams } from "@/lib/page";
import { apiGet, qs } from "@/lib/server-api";

export const metadata = { title: "Production orders" };

export default function ProductionOrdersPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Production orders" description="Manufacturing orders, linked sales orders and schedule status against the business date." />
      <Suspense fallback={<TableSkeleton />}>
        <Content searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Content({ searchParams }: { searchParams: SearchParams }) {
  const v = pickParams(await searchParams, ["status"]);
  const res = await apiGet<PageProductionOrderOut>(`/api/production-orders${qs({ status: v.status, limit: 200 })}`);
  if (!res.ok) return <ApiErrorState result={res} />;
  return (
    <>
      <FilterBar action="/production-orders" values={v} selects={[{ name: "status", label: "Status", options: ["Planned", "In Progress", "Completed", "On Hold", "Cancelled"].map((s) => ({ value: s, label: s })) }]} />
      <ResultCount shown={res.data.items.length} total={res.data.total} />
      <DataTable
        caption="Production orders"
        rows={res.data.items}
        rowKey={(m) => m.mo_id}
        empty="No production orders match."
        columns={[
          { header: "Production order", cell: (m) => <span className="font-medium">{m.mo_id}</span> },
          { header: "Created", cell: (m) => <DateText value={m.created_date} /> },
          { header: "Product", cell: (m) => <><EntityLink href={`/products/${m.product.id}`}>{m.product.id}</EntityLink><p className="text-xs text-muted">{m.product.name}</p></> },
          { header: "Planned", align: "right", cell: (m) => <Qty value={m.planned_quantity} unit={m.unit} /> },
          { header: "Status", cell: (m) => <StatusBadge status={m.status} /> },
          { header: "Target completion", cell: (m) => <DateText value={m.target_completion} /> },
          { header: "Sales order", cell: (m) => (m.sales_order_id ? <><EntityLink href={`/sales-orders/${m.sales_order_id}`}>{m.sales_order_id}</EntityLink><p className="text-xs text-muted">requested <DateText value={m.sales_order_requested_delivery} /></p></> : "—") },
          {
            header: "Schedule",
            cell: (m) =>
              m.behind_schedule ? <StatusBadge status="Behind schedule" tone="orange" /> : m.target_after_requested_delivery ? <StatusBadge status="Target after delivery date" tone="amber" /> : <StatusBadge status="On schedule" tone="green" />,
          },
        ]}
      />
    </>
  );
}
