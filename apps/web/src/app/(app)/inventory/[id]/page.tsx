import { Suspense } from "react";
import { DataTable } from "@/components/data-table";
import { ApiErrorState, DateText, EntityLink, KeyValues, PageHeader, Qty, Section, TableSkeleton } from "@/components/ui";
import type { InventoryBalanceDetail } from "@/lib/api-types.gen";
import { formatDateTime, titleCase } from "@/lib/format";
import type { IdParams } from "@/lib/page";
import { apiGet } from "@/lib/server-api";

export const metadata = { title: "Inventory balance" };

export default function InventoryBalancePage({ params }: { params: IdParams }) {
  return (
    <div className="mx-auto max-w-6xl">
      <Suspense fallback={<TableSkeleton />}>
        <Content params={params} />
      </Suspense>
    </div>
  );
}

async function Content({ params }: { params: IdParams }) {
  const { id } = await params;
  const res = await apiGet<InventoryBalanceDetail>(`/api/inventory/${encodeURIComponent(id)}`);
  if (!res.ok) return <><PageHeader title={`Inventory ${id}`} /><ApiErrorState result={res} /></>;
  const b = res.data;
  const itemHref = b.item_type === "RAW_MATERIAL" ? `/raw-materials/${b.item.id}` : `/products/${b.item.id}`;
  return (
    <div className="space-y-5">
      <PageHeader title={`Inventory ${b.inventory_id}`} description={<><EntityLink href={itemHref}>{b.item.id} · {b.item.name}</EntityLink> in {b.warehouse}</>} />
      <Section title="Balance">
        <KeyValues
          items={[
            ["On hand", <Qty key="o" value={b.on_hand_qty} unit={b.unit} />],
            ["Warehouse minimum", <Qty key="w" value={b.warehouse_reorder_level} unit={b.unit} unknown="—" />],
            ["Material reorder level", b.material_reorder_level ? <Qty key="m" value={b.material_reorder_level} unit={b.unit} /> : "n/a"],
          ]}
        />
      </Section>
      <Section title="Movement history" description="Append-only ledger; the movements add up to the balance.">
        <DataTable
          caption="Inventory movements"
          rows={b.movements}
          rowKey={(m) => String(m.movement_id)}
          empty="No movements recorded."
          columns={[
            { header: "Effective", cell: (m) => <DateText value={m.effective_date} /> },
            { header: "Type", cell: (m) => titleCase(m.movement_type) },
            { header: "Change", align: "right", cell: (m) => <Qty value={m.quantity_delta} unit={b.unit} /> },
            { header: "Balance after", align: "right", cell: (m) => <Qty value={m.balance_after} unit={b.unit} /> },
            { header: "Reference", cell: (m) => <span className="text-xs">{m.reference_type ? `${m.reference_type.replaceAll("_", " ")} ${m.reference_id ?? ""}` : "—"}</span> },
            { header: "Recorded by", cell: (m) => <span className="text-xs">{m.actor_employee_id ?? m.actor_type}</span> },
            { header: "Recorded at", cell: (m) => <span className="text-xs">{formatDateTime(m.occurred_at)}</span> },
            { header: "Reason", className: "max-w-xs text-xs text-muted", cell: (m) => m.reason ?? "—" },
          ]}
        />
      </Section>
    </div>
  );
}
