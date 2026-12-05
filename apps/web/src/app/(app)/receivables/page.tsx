import { Suspense } from "react";
import { DataTable } from "@/components/data-table";
import { ApiErrorState, DateText, EntityLink, Money, Notice, PageHeader, Stat, StatusBadge, TableSkeleton } from "@/components/ui";
import type { ReceivablesReport } from "@/lib/api-types.gen";
import { formatAed } from "@/lib/format";
import { apiGet } from "@/lib/server-api";

export const metadata = { title: "Receivables" };

export default function ReceivablesPage() {
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Receivables" description="Outstanding customer balances. Finance role only; the server denies every other role." />
      <Suspense fallback={<TableSkeleton />}>
        <Content />
      </Suspense>
    </div>
  );
}

async function Content() {
  const res = await apiGet<ReceivablesReport>("/api/finance/receivables");
  if (!res.ok) return <ApiErrorState result={res} />;
  const r = res.data;
  return (
    <div className="space-y-5">
      {r.provenance.synthetic ? (
        <Notice tone="amber" title="Supplemental demonstration data">
          {r.provenance.disclosure}
        </Notice>
      ) : null}
      <div className="grid gap-3 sm:grid-cols-3">
        <Stat label="Outstanding" value={formatAed(r.totals.outstanding_aed)} hint={`${r.totals.open_invoice_count} open invoices · ${r.totals.customers_with_outstanding} customers`} />
        <Stat label="Overdue" value={formatAed(r.totals.overdue_aed)} tone="red" />
        <Stat label="Not yet due" value={formatAed(r.totals.not_yet_due_aed)} />
      </div>
      <p className="text-xs text-muted">{r.definition} As of <DateText value={r.as_of} />.</p>
      <div className="grid gap-5 lg:grid-cols-[2fr_1fr]">
        <DataTable
          caption="Outstanding by customer"
          rows={r.customers}
          rowKey={(c) => c.customer.id}
          empty="No customer has an outstanding balance."
          columns={[
            { header: "Customer", cell: (c) => <><EntityLink href={`/customers/${c.customer.id}`}>{c.customer.name}</EntityLink>{c.customer.status === "On Hold" ? <p><StatusBadge status="On Hold" /></p> : null}</> },
            { header: "Terms", cell: (c) => c.payment_terms ?? "—" },
            { header: "Outstanding", align: "right", cell: (c) => <Money value={c.outstanding_aed} /> },
            { header: "Overdue", align: "right", cell: (c) => <Money value={c.overdue_aed} /> },
            { header: "Oldest due", cell: (c) => <DateText value={c.oldest_due_date} /> },
            { header: "Max days overdue", align: "right", cell: (c) => c.max_days_overdue },
          ]}
        />
        <DataTable
          caption="Aging"
          rows={r.aging}
          rowKey={(a) => a.bucket}
          columns={[
            { header: "Aging", cell: (a) => a.bucket },
            { header: "Invoices", align: "right", cell: (a) => a.invoice_count },
            { header: "Outstanding", align: "right", cell: (a) => <Money value={a.outstanding_aed} /> },
          ]}
        />
      </div>
      <DataTable
        caption="Open invoices"
        rows={r.invoices}
        rowKey={(i) => i.invoice_id}
        empty="No open invoices."
        columns={[
          { header: "Invoice", cell: (i) => <>{i.invoice_id}{i.synthetic ? <p><StatusBadge status="Synthetic" tone="amber" /></p> : null}</> },
          { header: "Customer", cell: (i) => i.customer.name },
          { header: "Issued", cell: (i) => <DateText value={i.issue_date} /> },
          { header: "Due", cell: (i) => <DateText value={i.due_date} /> },
          { header: "Amount", align: "right", cell: (i) => <Money value={i.amount_aed} /> },
          { header: "Paid", align: "right", cell: (i) => <Money value={i.amount_paid_aed} /> },
          { header: "Outstanding", align: "right", cell: (i) => <Money value={i.outstanding_aed} /> },
          { header: "Status", cell: (i) => <StatusBadge status={i.status} /> },
          { header: "Aging", cell: (i) => (i.days_overdue > 0 ? <StatusBadge status={i.aging_bucket} tone="orange" /> : i.aging_bucket) },
        ]}
      />
    </div>
  );
}
