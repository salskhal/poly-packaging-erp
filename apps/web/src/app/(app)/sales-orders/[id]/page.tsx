import { Suspense } from "react";
import { AttentionCell } from "@/components/attention";
import { DataTable } from "@/components/data-table";
import { HoldPanel } from "@/components/hold-panel";
import { ApiErrorState, DateText, EntityLink, KeyValues, Money, Notice, PageHeader, Qty, Section, StatusBadge, TableSkeleton } from "@/components/ui";
import type { SalesOrderDetail } from "@/lib/api-types.gen";
import { formatDateTime } from "@/lib/format";
import type { IdParams } from "@/lib/page";
import { apiGet } from "@/lib/server-api";

export const metadata = { title: "Sales order" };

export default function SalesOrderPage({ params }: { params: IdParams }) {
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
  const res = await apiGet<SalesOrderDetail>(`/api/sales-orders/${encodeURIComponent(id)}`);
  if (!res.ok) return <><PageHeader title={`Sales order ${id}`} /><ApiErrorState result={res} /></>;
  const o = res.data;
  const h = o.hold;
  return (
    <div className="space-y-5">
      <PageHeader title={`Sales order ${o.so_id}`} description={<><StatusBadge status={o.status} /> <span className="ml-2">Source: {o.record_source}</span></>} />
      {h.review_required ? (
        <Notice tone="amber" title="Authorised hold review required (BR07)">
          <p>{h.note}</p>
          <p className="mt-1 text-xs">
            Customer on hold: {h.customer_on_hold ? "yes" : "no"} · Order on hold: {h.order_on_hold ? "yes" : "no"} · Product on hold: {h.product_on_hold ? "yes" : "no"}
          </p>
        </Notice>
      ) : null}
      <HoldPanel soId={o.so_id} hold={h} />
      <div className="grid gap-5 lg:grid-cols-2">
        <Section title="Order">
          <KeyValues
            items={[
              ["Customer", <EntityLink key="c" href={`/customers/${o.customer.id}`}>{o.customer.id} · {o.customer.name}</EntityLink>],
              ["Customer status", <StatusBadge key="cs" status={o.customer.status ?? "—"} />],
              ["Product", <EntityLink key="p" href={`/products/${o.product.id}`}>{o.product.id} · {o.product.name}</EntityLink>],
              ["Quantity", <Qty key="q" value={o.quantity} unit={o.unit} />],
              ["Unit price", <Money key="u" value={o.unit_price_aed} />],
              ["Order value", <Money key="v" value={o.total_value_aed} />],
              ["Order date", <DateText key="d" value={o.order_date} />],
              ["Requested delivery", <DateText key="r" value={o.requested_delivery} />],
              ["Finished goods on hand", o.finished_goods_on_hand === null ? <span key="f" className="text-xs font-medium text-amber-800">No inventory record</span> : <Qty key="f" value={o.finished_goods_on_hand} unit={o.unit} />],
            ]}
          />
        </Section>
        <Section title="Requires attention?" description="Blocked, delayed and at-risk are separate classifications.">
          <AttentionCell attention={o.attention} full />
          {h.last_review_decision ? (
            <p className="mt-3 text-xs text-muted">
              Last hold review: {h.last_review_decision} by {h.last_reviewed_by?.name} on {formatDateTime(h.last_reviewed_at)}
            </p>
          ) : null}
        </Section>
      </div>
      <Section title="Production orders">
        <DataTable
          rows={o.production_orders}
          rowKey={(m) => m.mo_id}
          empty="No production order is linked to this sales order."
          columns={[
            { header: "Production order", cell: (m) => m.mo_id },
            { header: "Status", cell: (m) => <StatusBadge status={m.status} /> },
            { header: "Planned", align: "right", cell: (m) => <Qty value={m.planned_quantity} unit={m.unit} /> },
            { header: "Target completion", cell: (m) => <DateText value={m.target_completion} /> },
          ]}
        />
      </Section>
    </div>
  );
}
