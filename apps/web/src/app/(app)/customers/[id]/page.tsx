import { Suspense } from "react";
import { DataTable } from "@/components/data-table";
import { ApiErrorState, DateText, EntityLink, KeyValues, Money, Notice, PageHeader, Qty, Restricted, Section, StatusBadge, TableSkeleton } from "@/components/ui";
import type { CustomerDetail } from "@/lib/api-types.gen";
import { formatAed } from "@/lib/format";
import type { IdParams } from "@/lib/page";
import { apiGet } from "@/lib/server-api";

export const metadata = { title: "Customer" };

export default function CustomerPage({ params }: { params: IdParams }) {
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
  const res = await apiGet<CustomerDetail>(`/api/customers/${encodeURIComponent(id)}`);
  if (!res.ok) return <><PageHeader title={`Customer ${id}`} /><ApiErrorState result={res} /></>;
  const c = res.data;
  const finance = !c.restricted_fields.includes("receivables");
  return (
    <div className="space-y-5">
      <PageHeader title={`${c.customer_id} · ${c.name}`} description={<StatusBadge status={c.status} />} />
      {c.hold_note ? <Notice tone="amber" title="Customer on hold">{c.hold_note}</Notice> : null}
      <div className="grid gap-5 lg:grid-cols-2">
        <Section title="Details">
          <KeyValues
            items={[
              ["Country", c.country ?? "—"],
              ["Contact", c.contact_name ?? "—"],
              ["Email", c.email ?? "—"],
              ["Payment terms", c.payment_terms ?? <Restricted key="p" />],
              ["Products", c.products.length ? c.products.map((p) => <p key={p.id}><EntityLink href={`/products/${p.id}`}>{p.id}</EntityLink> {p.name}</p>) : "—"],
              ["Source", c.record_source],
            ]}
          />
        </Section>
        <Section title="Receivables" description={finance ? "Supplemental demonstration data (synthetic invoices)." : undefined}>
          {!finance ? (
            <p className="text-sm text-muted">Receivables are restricted to the Finance role.</p>
          ) : c.receivables ? (
            <KeyValues
              items={[
                ["Outstanding", formatAed(c.receivables.outstanding_aed)],
                ["Overdue", formatAed(c.receivables.overdue_aed)],
                ["Open invoices", String(c.receivables.open_invoice_count)],
                ["Oldest due date", <DateText key="d" value={c.receivables.oldest_due_date} />],
                ["Most days overdue", String(c.receivables.max_days_overdue)],
              ]}
            />
          ) : (
            <p className="text-sm text-muted">No outstanding balance.</p>
          )}
        </Section>
      </div>
      <Section title="Sales orders">
        <DataTable
          rows={c.sales_orders}
          rowKey={(o) => o.id}
          empty="No sales orders for this customer."
          columns={[
            { header: "Order", cell: (o) => <EntityLink href={`/sales-orders/${o.id}`}>{o.id}</EntityLink> },
            { header: "Date", cell: (o) => <DateText value={o.date} /> },
            { header: "Product", cell: (o) => `${o.item.id} · ${o.item.name}` },
            { header: "Quantity", align: "right", cell: (o) => <Qty value={o.quantity} unit={o.unit} /> },
            { header: "Value", align: "right", cell: (o) => <Money value={o.total_value_aed} /> },
            { header: "Status", cell: (o) => <StatusBadge status={o.status} /> },
            { header: "Attention", cell: (o) => <StatusBadge status={o.attention_level ?? "NONE"} /> },
          ]}
        />
      </Section>
    </div>
  );
}
