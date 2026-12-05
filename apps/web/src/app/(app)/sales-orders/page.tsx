import { Suspense } from "react";
import { DataTable, ResultCount } from "@/components/data-table";
import { FilterBar, pickParams } from "@/components/filter-bar";
import { AttentionCell } from "@/components/attention";
import { ApiErrorState, DateText, EntityLink, Money, PageHeader, Qty, StatusBadge, TableSkeleton } from "@/components/ui";
import type { PageSalesOrderOut } from "@/lib/api-types.gen";
import type { SearchParams } from "@/lib/page";
import { apiGet, qs } from "@/lib/server-api";

export const metadata = { title: "Sales orders" };

const STATUSES = ["In Production", "Pending Inventory", "Ready to Dispatch", "On Hold", "Released", "Dispatched", "Cancelled"];

export default function SalesOrdersPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader
        title="Sales orders"
        description="Each order shows whether it needs attention and why: blocked (BR07 hold), delayed (a date has passed) or at risk."
      />
      <Suspense fallback={<TableSkeleton />}>
        <Content searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Content({ searchParams }: { searchParams: SearchParams }) {
  const v = pickParams(await searchParams, ["status", "attention_only"]);
  const res = await apiGet<PageSalesOrderOut>(`/api/sales-orders${qs({ status: v.status, attention_only: v.attention_only === "true", limit: 200 })}`);
  if (!res.ok) return <ApiErrorState result={res} />;
  const page = res.data;
  return (
    <>
      <FilterBar
        action="/sales-orders"
        values={v}
        selects={[{ name: "status", label: "Status", options: STATUSES.map((s) => ({ value: s, label: s })) }]}
        toggles={[{ name: "attention_only", label: "Requires attention only" }]}
      />
      <ResultCount shown={page.items.length} total={page.total} restricted={page.restricted_fields} />
      <DataTable
        caption="Sales orders"
        rows={page.items}
        rowKey={(o) => o.so_id}
        empty="No sales orders match these filters."
        columns={[
          { header: "Order", cell: (o) => <EntityLink href={`/sales-orders/${o.so_id}`}>{o.so_id}</EntityLink> },
          { header: "Order date", cell: (o) => <DateText value={o.order_date} /> },
          { header: "Customer", cell: (o) => <><EntityLink href={`/customers/${o.customer.id}`}>{o.customer.name}</EntityLink>{o.customer.status === "On Hold" ? <p><StatusBadge status="On Hold" label="Customer on hold" /></p> : null}</> },
          { header: "Product", cell: (o) => <><span>{o.product.id}</span><p className="text-xs text-muted">{o.product.name}</p></> },
          { header: "Quantity", align: "right", cell: (o) => <Qty value={o.quantity} unit={o.unit} /> },
          { header: "Value", align: "right", cell: (o) => <Money value={o.total_value_aed} /> },
          { header: "Status", cell: (o) => <StatusBadge status={o.status} /> },
          { header: "Requested delivery", cell: (o) => <DateText value={o.requested_delivery} /> },
          { header: "Attention", className: "max-w-md", cell: (o) => <AttentionCell attention={o.attention} /> },
        ]}
      />
    </>
  );
}
