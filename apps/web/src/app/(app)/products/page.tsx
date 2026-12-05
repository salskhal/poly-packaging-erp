import { Suspense } from "react";
import { DataTable, ResultCount } from "@/components/data-table";
import { FilterBar, pickParams } from "@/components/filter-bar";
import { ApiErrorState, EntityLink, PageHeader, StatusBadge, TableSkeleton } from "@/components/ui";
import type { PageProductOut } from "@/lib/api-types.gen";
import type { SearchParams } from "@/lib/page";
import { apiGet, qs } from "@/lib/server-api";

export const metadata = { title: "Products" };

export default function ProductsPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Products" description="Finished packaging SKUs. Stock is shown on each product and on the Inventory page." />
      <Suspense fallback={<TableSkeleton />}>
        <Content searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Content({ searchParams }: { searchParams: SearchParams }) {
  const v = pickParams(await searchParams, ["q", "status"]);
  const res = await apiGet<PageProductOut>(`/api/products${qs({ q: v.q, status: v.status, limit: 200 })}`);
  if (!res.ok) return <ApiErrorState result={res} />;
  return (
    <>
      <FilterBar action="/products" values={v} search="SKU, name or category" selects={[{ name: "status", label: "Status", options: ["Active", "On Hold", "Inactive"].map((s) => ({ value: s, label: s })) }]} />
      <ResultCount shown={res.data.items.length} total={res.data.total} />
      <DataTable
        caption="Products"
        rows={res.data.items}
        rowKey={(p) => p.sku}
        empty="No products match."
        columns={[
          { header: "SKU", cell: (p) => <EntityLink href={`/products/${p.sku}`}>{p.sku}</EntityLink> },
          { header: "Product", cell: (p) => p.product_name },
          { header: "Category", cell: (p) => p.product_category ?? "—" },
          { header: "Packaging", cell: (p) => `${p.packaging_type ?? "—"} · ${p.pack_size ?? "—"}` },
          { header: "Primary customer", cell: (p) => (p.primary_customer ? <EntityLink href={`/customers/${p.primary_customer.id}`}>{p.primary_customer.name}</EntityLink> : p.source_primary_customer_name ?? "—") },
          { header: "Status", cell: (p) => <StatusBadge status={p.status} /> },
        ]}
      />
    </>
  );
}
