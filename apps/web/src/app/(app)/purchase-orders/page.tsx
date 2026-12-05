import { Suspense } from "react";
import { DataTable, ResultCount } from "@/components/data-table";
import { FilterBar, pickParams } from "@/components/filter-bar";
import { ApiErrorState, DateText, EntityLink, Money, PageHeader, Qty, StatusBadge, TableSkeleton } from "@/components/ui";
import type { PagePurchaseOrderOut } from "@/lib/api-types.gen";
import type { SearchParams } from "@/lib/page";
import { apiGet, qs } from "@/lib/server-api";

export const metadata = { title: "Purchase orders" };

export default function PurchaseOrdersPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader
        title="Purchase orders"
        description="Ordered, received and outstanding quantities. An unrecorded historical received quantity is shown as unknown, never as zero."
      />
      <Suspense fallback={<TableSkeleton />}>
        <Content searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Content({ searchParams }: { searchParams: SearchParams }) {
  const v = pickParams(await searchParams, ["status", "open_only", "overdue_only"]);
  const res = await apiGet<PagePurchaseOrderOut>(
    `/api/purchase-orders${qs({ status: v.status, open_only: v.open_only === "true", overdue_only: v.overdue_only === "true", limit: 200 })}`,
  );
  if (!res.ok) return <ApiErrorState result={res} />;
  const page = res.data;
  return (
    <>
      <FilterBar
        action="/purchase-orders"
        values={v}
        selects={[{ name: "status", label: "Status", options: ["Open", "Partially Received", "Received", "Cancelled"].map((s) => ({ value: s, label: s })) }]}
        toggles={[{ name: "open_only", label: "Pending only" }, { name: "overdue_only", label: "Overdue only" }]}
      />
      <ResultCount shown={page.items.length} total={page.total} restricted={page.restricted_fields} />
      <DataTable
        caption="Purchase orders"
        rows={page.items}
        rowKey={(p) => p.po_id}
        empty="No purchase orders match these filters."
        columns={[
          { header: "PO", cell: (p) => <EntityLink href={`/purchase-orders/${p.po_id}`}>{p.po_id}</EntityLink> },
          { header: "PO date", cell: (p) => <DateText value={p.po_date} /> },
          { header: "Vendor", cell: (p) => <EntityLink href={`/vendors/${p.vendor.id}`}>{p.vendor.name}</EntityLink> },
          { header: "Material", cell: (p) => <><EntityLink href={`/raw-materials/${p.material.id}`}>{p.material.id}</EntityLink><p className="text-xs text-muted">{p.material.name}</p></> },
          { header: "Ordered", align: "right", cell: (p) => <Qty value={p.quantity} unit={p.unit} /> },
          { header: "Received", align: "right", cell: (p) => <Qty value={p.quantity_received} unit={p.unit} unknown="Not recorded" /> },
          { header: "Outstanding", align: "right", cell: (p) => <Qty value={p.outstanding_quantity} unit={p.unit} unknown="Unknown" /> },
          { header: "Value", align: "right", cell: (p) => <Money value={p.total_value_aed} /> },
          { header: "Status", cell: (p) => <StatusBadge status={p.status} /> },
          { header: "Expected delivery", cell: (p) => <><DateText value={p.expected_delivery} />{p.overdue ? <p><StatusBadge status="Overdue" tone="orange" label={`Overdue ${p.days_overdue}d`} /></p> : null}</> },
        ]}
      />
    </>
  );
}
