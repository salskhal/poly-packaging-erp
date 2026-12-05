import { Suspense } from "react";
import { DataTable } from "@/components/data-table";
import { ApiErrorState, DateText, EntityLink, KeyValues, Money, Notice, PageHeader, Qty, Section, StatusBadge, TableSkeleton } from "@/components/ui";
import type { RawMaterialDetail } from "@/lib/api-types.gen";
import type { IdParams } from "@/lib/page";
import { apiGet } from "@/lib/server-api";

export const metadata = { title: "Raw material" };

export default function RawMaterialPage({ params }: { params: IdParams }) {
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
  const res = await apiGet<RawMaterialDetail>(`/api/raw-materials/${encodeURIComponent(id)}`);
  if (!res.ok) return <><PageHeader title={`Raw material ${id}`} /><ApiErrorState result={res} /></>;
  const m = res.data;
  const p = m.position;
  return (
    <div className="space-y-5">
      <PageHeader title={`${m.material_id} · ${m.name}`} description={m.coverage_status ? <StatusBadge status={m.coverage_status} /> : undefined} />
      {p ? <Notice tone={p.coverage_status === "SUFFICIENT" ? "gray" : "amber"}>{p.explanation}</Notice> : null}
      <div className="grid gap-5 lg:grid-cols-2">
        <Section title="Material">
          <KeyValues
            items={[
              ["Category", m.category ?? "—"],
              ["Unit", m.unit],
              ["Unit cost", <Money key="c" value={m.unit_cost_aed} />],
              ["Preferred vendor", m.preferred_vendor ? <span key="v"><EntityLink href={`/vendors/${m.preferred_vendor.id}`}>{m.preferred_vendor.id} · {m.preferred_vendor.name}</EntityLink> {m.preferred_vendor.status !== "Active" ? <StatusBadge status={m.preferred_vendor.status ?? ""} /> : null}</span> : "—"],
              ["Material reorder level (BR05)", <Qty key="r" value={m.material_reorder_level} unit={m.unit} />],
            ]}
          />
        </Section>
        {p ? (
          <Section title="Stock position">
            <KeyValues
              items={[
                ["On hand (all warehouses)", <Qty key="o" value={p.on_hand} unit={p.unit} />],
                ["Shortfall", <Qty key="s" value={p.shortfall} unit={p.unit} />],
                ["Known inbound", <Qty key="k" value={p.known_inbound_quantity} unit={p.unit} />],
                ["Unknown inbound exists", p.unknown_inbound_exists ? "Yes" : "No"],
                ["Remaining uncovered", p.coverage_status === "SUFFICIENT" ? "—" : <Qty key="r" value={p.remaining_shortfall} unit={p.unit} unknown="Indeterminate" />],
              ]}
            />
          </Section>
        ) : null}
      </div>
      {p ? (
        <Section title="Warehouse balances" description="Warehouse minimum = Inventory.Reorder_Level (reference only).">
          <DataTable
            rows={p.warehouses}
            rowKey={(w) => w.inventory_id}
            columns={[
              { header: "Inventory ID", cell: (w) => <EntityLink href={`/inventory/${w.inventory_id}`}>{w.inventory_id}</EntityLink> },
              { header: "Warehouse", cell: (w) => w.warehouse },
              { header: "On hand", align: "right", cell: (w) => <Qty value={w.on_hand_qty} unit={w.unit} /> },
              { header: "Warehouse minimum", align: "right", cell: (w) => <Qty value={w.warehouse_reorder_level} unit={w.unit} unknown="—" /> },
              { header: "Below warehouse minimum", cell: (w) => (w.below_warehouse_reorder ? "Yes" : "No") },
              { header: "Counted", cell: (w) => (w.unit_compatible ? "Yes" : "No (different unit)") },
            ]}
          />
        </Section>
      ) : null}
      <Section title="Purchase orders">
        <DataTable
          rows={m.purchase_orders}
          rowKey={(o) => o.id}
          empty="No purchase orders for this material."
          columns={[
            { header: "PO", cell: (o) => <EntityLink href={`/purchase-orders/${o.id}`}>{o.id}</EntityLink> },
            { header: "Date", cell: (o) => <DateText value={o.date} /> },
            { header: "Vendor", cell: (o) => o.item.name },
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
