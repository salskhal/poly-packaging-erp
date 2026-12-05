import { Suspense } from "react";
import { DataTable } from "@/components/data-table";
import { ApiErrorState, DateText, EntityLink, KeyValues, Money, PageHeader, Qty, Section, StatusBadge, TableSkeleton } from "@/components/ui";
import type { ProductDetail } from "@/lib/api-types.gen";
import { formatQty } from "@/lib/format";
import type { IdParams } from "@/lib/page";
import { apiGet } from "@/lib/server-api";

export const metadata = { title: "Product" };

export default function ProductPage({ params }: { params: IdParams }) {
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
  const res = await apiGet<ProductDetail>(`/api/products/${encodeURIComponent(id)}`);
  if (!res.ok) return <><PageHeader title={`Product ${id}`} /><ApiErrorState result={res} /></>;
  const p = res.data;
  return (
    <div className="space-y-5">
      <PageHeader title={`${p.sku} · ${p.product_name}`} description={<StatusBadge status={p.status} />} />
      <Section title="Details">
        <KeyValues
          items={[
            ["Category", p.product_category ?? "—"],
            ["Packaging", `${p.packaging_type ?? "—"} · ${p.pack_size ?? "—"}`],
            ["Primary customer", p.primary_customer ? <EntityLink key="c" href={`/customers/${p.primary_customer.id}`}>{p.primary_customer.id} · {p.primary_customer.name}</EntityLink> : "—"],
            ["Source customer name", p.source_primary_customer_name ?? "—"],
            ["Stock", p.stock === null ? "Restricted" : p.stock.has_inventory_record ? p.stock.warehouses.map((w) => <p key={w.inventory_id}>{w.warehouse}: {formatQty(w.on_hand_qty, w.unit)} (warehouse minimum {w.warehouse_reorder_level ? formatQty(w.warehouse_reorder_level, w.unit) : "—"})</p>) : <span key="s" className="text-xs font-medium text-amber-800">No inventory record</span>],
          ]}
        />
      </Section>
      <Section title="Sales orders">
        <DataTable
          rows={p.sales_orders}
          rowKey={(o) => o.id}
          empty="No sales orders for this product."
          columns={[
            { header: "Order", cell: (o) => <EntityLink href={`/sales-orders/${o.id}`}>{o.id}</EntityLink> },
            { header: "Customer", cell: (o) => o.item.name },
            { header: "Quantity", align: "right", cell: (o) => <Qty value={o.quantity} unit={o.unit} /> },
            { header: "Value", align: "right", cell: (o) => <Money value={o.total_value_aed} /> },
            { header: "Status", cell: (o) => <StatusBadge status={o.status} /> },
            { header: "Attention", cell: (o) => <StatusBadge status={o.attention_level ?? "NONE"} /> },
          ]}
        />
      </Section>
      <Section title="Production orders">
        <DataTable
          rows={p.production_orders}
          rowKey={(o) => o.id}
          empty="No production orders for this product."
          columns={[
            { header: "Production order", cell: (o) => o.id },
            { header: "Created", cell: (o) => <DateText value={o.date} /> },
            { header: "Sales order", cell: (o) => (o.item.id ? <EntityLink href={`/sales-orders/${o.item.id}`}>{o.item.id}</EntityLink> : "—") },
            { header: "Planned", align: "right", cell: (o) => <Qty value={o.quantity} unit={o.unit} /> },
            { header: "Status", cell: (o) => <StatusBadge status={o.status} /> },
            { header: "Target", cell: (o) => <DateText value={o.due_date} /> },
          ]}
        />
      </Section>
    </div>
  );
}
