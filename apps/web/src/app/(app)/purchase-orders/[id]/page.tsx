import { Suspense } from "react";
import { DataTable } from "@/components/data-table";
import { ReceiptForm } from "@/components/receipt-form";
import { ApiErrorState, DateText, EntityLink, KeyValues, Money, Notice, PageHeader, Qty, Restricted, Section, StatusBadge, TableSkeleton } from "@/components/ui";
import type { PurchaseOrderDetail } from "@/lib/api-types.gen";
import { formatDateTime } from "@/lib/format";
import type { IdParams } from "@/lib/page";
import { apiGet } from "@/lib/server-api";

export const metadata = { title: "Purchase order" };

export default function PurchaseOrderPage({ params }: { params: IdParams }) {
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
  const res = await apiGet<PurchaseOrderDetail>(`/api/purchase-orders/${encodeURIComponent(id)}`);
  if (!res.ok) return <><PageHeader title={`Purchase order ${id}`} /><ApiErrorState result={res} /></>;
  const p = res.data;
  return (
    <div className="space-y-5">
      <PageHeader title={`Purchase order ${p.po_id}`} description={<><StatusBadge status={p.status} /> <span className="ml-2">Source: {p.record_source}</span></>} />
      {!p.outstanding_known ? <Notice tone="amber" title="Outstanding quantity unknown">{p.receipt_note}</Notice> : null}
      {p.overdue ? <Notice tone="amber" title="Overdue">Expected delivery passed {p.days_overdue} day(s) ago and the order is still {p.status.toLowerCase()}.</Notice> : null}
      <Section title="Order">
        <KeyValues
          items={[
            ["Vendor", <EntityLink key="v" href={`/vendors/${p.vendor.id}`}>{p.vendor.id} · {p.vendor.name}</EntityLink>],
            ["Material", <EntityLink key="m" href={`/raw-materials/${p.material.id}`}>{p.material.id} · {p.material.name}</EntityLink>],
            ["Purchase request", p.purchase_request_id ? <EntityLink key="pr" href={`/purchase-requests/${p.purchase_request_id}`}>{p.purchase_request_id}</EntityLink> : "None (historical source PO)"],
            ["Ordered", <Qty key="o" value={p.quantity} unit={p.unit} />],
            ["Received", <Qty key="r" value={p.quantity_received} unit={p.unit} unknown="Not recorded in source" />],
            ["Outstanding", <Qty key="out" value={p.outstanding_quantity} unit={p.unit} unknown="Unknown" />],
            ["Received-quantity basis", p.quantity_received_basis.replaceAll("_", " ")],
            ["Unit cost", <Money key="u" value={p.unit_cost_aed} />],
            ["Total value", <Money key="t" value={p.total_value_aed} />],
            ["PO date", <DateText key="d" value={p.po_date} />],
            ["Expected delivery", <DateText key="e" value={p.expected_delivery} />],
            ["Created by", p.created_by ? `${p.created_by.name} (${p.created_by.id})` : "—"],
          ]}
        />
        {p.outstanding_known && p.receipt_note ? <p className="mt-3 text-xs text-muted">{p.receipt_note}</p> : null}
      </Section>
      <ReceiptForm poId={p.po_id} unit={p.unit} outstanding={p.outstanding_quantity} receiving={p.receiving} />
      <Section title="Goods receipt history">
        <DataTable
          rows={p.goods_receipts}
          rowKey={(g) => String(g.receipt_id)}
          empty="No goods receipts have been posted in the application."
          columns={[
            { header: "Receipt", cell: (g) => g.receipt_id },
            { header: "Quantity", align: "right", cell: (g) => <Qty value={g.quantity} unit={p.unit} /> },
            { header: "Received by", cell: (g) => g.received_by.name },
            { header: "Destination", cell: (g) => <><EntityLink href={`/inventory/${g.inventory_id}`}>{g.inventory_id}</EntityLink><p className="text-xs text-muted">{g.warehouse}</p></> },
            { header: "Received at", cell: (g) => formatDateTime(g.received_at) },
            { header: "Notes", cell: (g) => (p.restricted_fields.includes("goods_receipts.notes") ? <Restricted /> : (g.notes ?? "—")) },
          ]}
        />
      </Section>
    </div>
  );
}
