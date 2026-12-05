import { Suspense } from "react";
import { DataTable } from "@/components/data-table";
import { FilterBar, pickParams } from "@/components/filter-bar";
import { ApiErrorState, EntityLink, Notice, PageHeader, Qty, Section, StatusBadge, TableSkeleton } from "@/components/ui";
import type { InventorySummary, LowStockReport, MaterialStockPosition, PageInventoryBalanceOut } from "@/lib/api-types.gen";
import { formatQty } from "@/lib/format";
import type { SearchParams } from "@/lib/page";
import { apiGet, qs } from "@/lib/server-api";

export const metadata = { title: "Inventory" };

const COVERAGE = [
  { value: "BELOW_REORDER_UNCOVERED", label: "Shortage – uncovered" },
  { value: "BELOW_REORDER_COVERED_BY_INBOUND", label: "Shortage – covered by inbound PO" },
  { value: "BELOW_REORDER_INBOUND_UNCONFIRMED", label: "Shortage – inbound unconfirmed" },
  { value: "SUFFICIENT", label: "Sufficient" },
];

export default function InventoryPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader
        title="Inventory"
        description="Raw-material reorder positions (BR05), finished goods and every warehouse balance, computed from current records."
      />
      <Suspense fallback={<TableSkeleton />}>
        <InventoryContent searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

function Remaining({ p }: { p: MaterialStockPosition }) {
  if (p.coverage_status === "SUFFICIENT") return <span className="text-muted">—</span>;
  if (p.remaining_shortfall === null)
    return <span className="text-xs font-medium text-amber-800">Indeterminate (unknown inbound)</span>;
  return <Qty value={p.remaining_shortfall} unit={p.unit} />;
}

async function InventoryContent({ searchParams }: { searchParams: SearchParams }) {
  const v = pickParams(await searchParams, ["coverage", "item_type", "warehouse"]);
  const [low, summary, balances] = await Promise.all([
    apiGet<LowStockReport>("/api/reports/low-stock?include_sufficient=true"),
    apiGet<InventorySummary>("/api/inventory/summary"),
    apiGet<PageInventoryBalanceOut>(`/api/inventory${qs({ item_type: v.item_type, warehouse: v.warehouse, limit: 200 })}`),
  ]);
  if (!low.ok) return <ApiErrorState result={low} />;
  if (!summary.ok) return <ApiErrorState result={summary} />;
  if (!balances.ok) return <ApiErrorState result={balances} />;
  const s = low.data.summary;
  const materials = low.data.materials.filter((m) => !v.coverage || m.coverage_status === v.coverage);
  const warehouses = [...new Set(summary.data.by_warehouse.map((w) => w.key))];

  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <CoverageCard label="Uncovered shortages" ids={s.uncovered} tone="red" hint="Action list: no inbound cover" />
        <CoverageCard label="Covered by inbound PO" ids={s.covered_by_known_inbound} tone="blue" hint="Known outstanding PO quantity closes the gap" />
        <CoverageCard label="Inbound unconfirmed" ids={s.inbound_unconfirmed} tone="amber" hint="Open PO with unknown outstanding quantity" />
        <CoverageCard label="Sufficient" ids={s.sufficient} tone="green" hint="At or above the material reorder level" />
      </div>
      <Notice tone="blue" title="How shortages are classified">
        <p>{low.data.rule}</p>
        {low.data.disclosures.map((d) => (
          <p key={d} className="mt-1 text-xs">{d}</p>
        ))}
      </Notice>

      <Section
        title="Raw-material reorder positions"
        description="Material reorder level = Raw_Materials.Reorder_Level (BR05 trigger). Warehouse minimum = Inventory.Reorder_Level, shown for reference."
      >
        <FilterBar action="/inventory" values={v} selects={[{ name: "coverage", label: "Coverage", options: COVERAGE }]} />
        <DataTable
          caption="Raw-material reorder positions"
          rows={materials}
          rowKey={(m) => m.material_id}
          empty="No materials in this classification."
          columns={[
            { header: "Material", cell: (m) => <><EntityLink href={`/raw-materials/${m.material_id}`}>{m.material_id}</EntityLink><p className="text-xs text-muted">{m.name}</p></> },
            { header: "Status", cell: (m) => <StatusBadge status={m.coverage_status} /> },
            { header: "On hand", align: "right", cell: (m) => (m.has_inventory_record ? <Qty value={m.on_hand} unit={m.unit} /> : <span className="text-xs text-amber-800">No record</span>) },
            { header: "Material reorder level", align: "right", cell: (m) => <Qty value={m.material_reorder_level} unit={m.unit} /> },
            {
              header: "Warehouse minimum",
              cell: (m) =>
                m.warehouses.map((w) => (
                  <p key={w.inventory_id} className="whitespace-nowrap text-xs">
                    {w.warehouse}: {w.warehouse_reorder_level ? formatQty(w.warehouse_reorder_level, w.unit) : "—"}
                    {w.below_warehouse_reorder ? <span className="ml-1 font-medium text-red-700">below</span> : null}
                    {!w.unit_compatible ? <span className="ml-1 text-amber-800">(unit excluded)</span> : null}
                  </p>
                )),
            },
            { header: "Shortfall", align: "right", cell: (m) => (m.below_reorder ? <Qty value={m.shortfall} unit={m.unit} /> : <span className="text-muted">—</span>) },
            {
              header: "Inbound (open POs)",
              cell: (m) =>
                m.inbound_purchase_orders.length === 0 ? (
                  <span className="text-muted">None</span>
                ) : (
                  m.inbound_purchase_orders.map((p) => (
                    <p key={p.po_id} className="whitespace-nowrap text-xs">
                      <EntityLink href={`/purchase-orders/${p.po_id}`}>{p.po_id}</EntityLink>:{" "}
                      <Qty value={p.outstanding_quantity} unit={p.unit} unknown="outstanding unknown" />
                    </p>
                  ))
                ),
            },
            { header: "Remaining uncovered", align: "right", cell: (m) => <Remaining p={m} /> },
            { header: "Explanation", className: "min-w-72 max-w-sm text-xs text-muted", cell: (m) => m.explanation },
          ]}
        />
      </Section>

      <Section title="Finished goods" description="Products have no material-level reorder point; the warehouse minimum is shown.">
        <DataTable
          caption="Finished goods"
          rows={summary.data.finished_goods}
          rowKey={(f) => f.sku}
          columns={[
            { header: "SKU", cell: (f) => <><EntityLink href={`/products/${f.sku}`}>{f.sku}</EntityLink><p className="text-xs text-muted">{f.product_name}</p></> },
            { header: "Product status", cell: (f) => <StatusBadge status={f.product_status} /> },
            { header: "On hand", align: "right", cell: (f) => (f.has_inventory_record ? f.on_hand.map((q) => <p key={q.unit}><Qty value={q.quantity} unit={q.unit} /></p>) : <span className="text-xs font-medium text-amber-800">No inventory record</span>) },
            { header: "Warehouse minimum", cell: (f) => f.warehouses.map((w) => <p key={w.inventory_id} className="text-xs">{w.warehouse}: {w.warehouse_reorder_level ? formatQty(w.warehouse_reorder_level, w.unit) : "—"}</p>) },
            { header: "Below warehouse minimum", cell: (f) => (f.below_warehouse_reorder === null ? "—" : f.below_warehouse_reorder ? <StatusBadge status="Below" tone="red" /> : <StatusBadge status="OK" tone="green" />) },
          ]}
        />
      </Section>

      <Section title="Warehouse balances" description={summary.data.note}>
        <div className="mb-3 flex flex-wrap gap-4 text-xs text-muted">
          {summary.data.by_warehouse.map((w) => (
            <span key={w.key}>
              <span className="font-semibold text-foreground">{w.key}</span>: {w.totals.map((t) => formatQty(t.quantity, t.unit)).join(" · ")}
            </span>
          ))}
        </div>
        <FilterBar
          action="/inventory"
          values={v}
          selects={[
            { name: "item_type", label: "Item type", options: [{ value: "RAW_MATERIAL", label: "Raw material" }, { value: "FINISHED_GOOD", label: "Finished good" }] },
            { name: "warehouse", label: "Warehouse", options: warehouses.map((w) => ({ value: w, label: w })) },
          ]}
        />
        <DataTable
          caption="Warehouse balances"
          rows={balances.data.items}
          rowKey={(b) => b.inventory_id}
          columns={[
            { header: "Inventory ID", cell: (b) => <EntityLink href={`/inventory/${b.inventory_id}`}>{b.inventory_id}</EntityLink> },
            { header: "Item", cell: (b) => <><span className="font-medium">{b.item.id}</span><p className="text-xs text-muted">{b.item.name}</p></> },
            { header: "Type", cell: (b) => (b.item_type === "RAW_MATERIAL" ? "Raw material" : "Finished good") },
            { header: "Warehouse", cell: (b) => b.warehouse },
            { header: "On hand", align: "right", cell: (b) => <Qty value={b.on_hand_qty} unit={b.unit} /> },
            { header: "Warehouse minimum", align: "right", cell: (b) => <Qty value={b.warehouse_reorder_level} unit={b.unit} unknown="—" /> },
            { header: "Material reorder level", align: "right", cell: (b) => (b.material_reorder_level ? <Qty value={b.material_reorder_level} unit={b.unit} /> : <span className="text-muted">n/a</span>) },
            { header: "Target stock", align: "right", cell: (b) => <Qty value={b.target_stock_qty} unit={b.unit} unknown="—" /> },
            { header: "Source date", cell: (b) => b.source_last_updated ?? "—" },
          ]}
        />
      </Section>
    </div>
  );
}

function CoverageCard({ label, ids, tone, hint }: { label: string; ids: string[]; tone: "red" | "blue" | "amber" | "green"; hint: string }) {
  const color = { red: "text-red-700", blue: "text-blue-800", amber: "text-amber-800", green: "text-green-700" }[tone];
  return (
    <div className="rounded-lg border border-border bg-surface p-4">
      <p className="text-xs font-medium uppercase tracking-wide text-muted">{label}</p>
      <p className={`mt-1 text-2xl font-semibold ${color}`}>{ids.length}</p>
      <p className="mt-1 text-xs text-muted">{ids.length ? ids.join(", ") : "None"}</p>
      <p className="mt-1 text-[11px] text-muted">{hint}</p>
    </div>
  );
}
