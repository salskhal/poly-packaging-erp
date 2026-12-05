import { Suspense } from "react";
import { DataTable } from "@/components/data-table";
import { ApiErrorState, DateText, EntityLink, KeyValues, Money, Notice, PageHeader, Qty, Section, StatusBadge, TableSkeleton } from "@/components/ui";
import type { VendorDetail } from "@/lib/api-types.gen";
import type { IdParams } from "@/lib/page";
import { apiGet } from "@/lib/server-api";

export const metadata = { title: "Vendor" };

export default function VendorPage({ params }: { params: IdParams }) {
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
  const res = await apiGet<VendorDetail>(`/api/vendors/${encodeURIComponent(id)}`);
  if (!res.ok) return <><PageHeader title={`Vendor ${id}`} /><ApiErrorState result={res} /></>;
  const x = res.data;
  return (
    <div className="space-y-5">
      <PageHeader title={`${x.vendor_id} · ${x.name}`} description={<StatusBadge status={x.status} />} />
      {x.status_note ? <Notice tone="amber">{x.status_note}</Notice> : null}
      <Section title="Details">
        <KeyValues
          items={[
            ["Category", x.category ?? "—"],
            ["Country", x.country ?? "—"],
            ["Lead time", x.lead_time_days === null ? "—" : `${x.lead_time_days} days`],
            ["Email", x.email ?? "—"],
            ["Preferred vendor for", x.preferred_for_materials.length ? x.preferred_for_materials.map((m) => <p key={m.id}><EntityLink href={`/raw-materials/${m.id}`}>{m.id}</EntityLink> {m.name}</p>) : "—"],
          ]}
        />
      </Section>
      <Section title="Purchase orders">
        <DataTable
          rows={x.purchase_orders}
          rowKey={(o) => o.id}
          empty="No purchase orders with this vendor."
          columns={[
            { header: "PO", cell: (o) => <EntityLink href={`/purchase-orders/${o.id}`}>{o.id}</EntityLink> },
            { header: "Date", cell: (o) => <DateText value={o.date} /> },
            { header: "Material", cell: (o) => `${o.item.id} · ${o.item.name}` },
            { header: "Quantity", align: "right", cell: (o) => <Qty value={o.quantity} unit={o.unit} /> },
            { header: "Value", align: "right", cell: (o) => <Money value={o.total_value_aed} /> },
            { header: "Status", cell: (o) => <StatusBadge status={o.status} /> },
            { header: "Expected", cell: (o) => <DateText value={o.due_date} /> },
          ]}
        />
      </Section>
    </div>
  );
}
