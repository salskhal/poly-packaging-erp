import { Suspense } from "react";
import { DataTable, ResultCount } from "@/components/data-table";
import { FilterBar, pickParams } from "@/components/filter-bar";
import { ApiErrorState, EntityLink, Money, PageHeader, Qty, StatusBadge, TableSkeleton } from "@/components/ui";
import type { PageRawMaterialOut } from "@/lib/api-types.gen";
import type { SearchParams } from "@/lib/page";
import { apiGet, qs } from "@/lib/server-api";

export const metadata = { title: "Raw materials" };

export default function RawMaterialsPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Raw materials" description="Material master with the material-level reorder level (BR05) and current stock classification." />
      <Suspense fallback={<TableSkeleton />}>
        <Content searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Content({ searchParams }: { searchParams: SearchParams }) {
  const v = pickParams(await searchParams, ["q"]);
  const res = await apiGet<PageRawMaterialOut>(`/api/raw-materials${qs({ q: v.q, limit: 200 })}`);
  if (!res.ok) return <ApiErrorState result={res} />;
  return (
    <>
      <FilterBar action="/raw-materials" values={v} search="ID, name or category" />
      <ResultCount shown={res.data.items.length} total={res.data.total} restricted={res.data.restricted_fields} />
      <DataTable
        caption="Raw materials"
        rows={res.data.items}
        rowKey={(m) => m.material_id}
        empty="No materials match."
        columns={[
          { header: "Material", cell: (m) => <EntityLink href={`/raw-materials/${m.material_id}`}>{m.material_id}</EntityLink> },
          { header: "Name", cell: (m) => <>{m.name}<p className="text-xs text-muted">{m.category}</p></> },
          { header: "Preferred vendor", cell: (m) => (m.preferred_vendor ? <>{m.preferred_vendor.name}{m.preferred_vendor.status !== "Active" ? <p><StatusBadge status={m.preferred_vendor.status ?? ""} /></p> : null}</> : "—") },
          { header: "Unit cost", align: "right", cell: (m) => <Money value={m.unit_cost_aed} /> },
          { header: "On hand", align: "right", cell: (m) => <Qty value={m.on_hand} unit={m.unit} unknown="—" /> },
          { header: "Material reorder level", align: "right", cell: (m) => <Qty value={m.material_reorder_level} unit={m.unit} /> },
          { header: "Stock status", cell: (m) => (m.coverage_status ? <StatusBadge status={m.coverage_status} /> : "—") },
        ]}
      />
    </>
  );
}
