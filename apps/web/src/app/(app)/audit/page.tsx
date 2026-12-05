import Link from "next/link";
import { Suspense } from "react";
import { DataTable, ResultCount } from "@/components/data-table";
import { FilterBar, pickParams } from "@/components/filter-bar";
import { ApiErrorState, EntityLink, PageHeader, StatusBadge, TableSkeleton } from "@/components/ui";
import type { AuditPage } from "@/lib/api-types.gen";
import { formatDateTime } from "@/lib/format";
import { entityHref } from "@/lib/links";
import type { SearchParams } from "@/lib/page";
import { apiGet, qs } from "@/lib/server-api";

export const metadata = { title: "Audit trail" };
const PAGE = 50;
const AREAS = ["purchase_request", "approval", "purchase_order", "goods_receipt", "sales_order", "authz", "auth", "security"];

export default function AuditTrailPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title="Audit trail" description="Append-only record of business actions and refusals. Restricted values are withheld according to your role." />
      <Suspense fallback={<TableSkeleton />}>
        <Content searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Content({ searchParams }: { searchParams: SearchParams }) {
  const v = pickParams(await searchParams, ["q", "action", "outcome", "offset"]);
  const offset = Math.max(0, Number.parseInt(v.offset ?? "0", 10) || 0);
  const res = await apiGet<AuditPage>(`/api/audit${qs({ entity_id: v.q?.trim(), action: v.action, outcome: v.outcome, limit: PAGE, offset })}`);
  if (!res.ok) return <ApiErrorState result={res} />;
  const page = res.data;
  const pageLink = (to: number) => `/audit${qs({ q: v.q, action: v.action, outcome: v.outcome, offset: to })}`;
  return (
    <>
      <FilterBar
        action="/audit"
        values={{ q: v.q, action: v.action, outcome: v.outcome }}
        search="Record ID, e.g. PR-2026-001"
        selects={[
          { name: "action", label: "Area", options: AREAS.map((a) => ({ value: `${a}.`, label: a.replaceAll("_", " ") })) },
          { name: "outcome", label: "Outcome", options: ["success", "denied", "failed"].map((o) => ({ value: o, label: o })) },
        ]}
      />
      <ResultCount shown={page.items.length} total={page.total} />
      <DataTable
        caption="Audit events"
        rows={page.items}
        rowKey={(e) => e.event_id}
        empty="No audit events match."
        columns={[
          { header: "When", cell: (e) => formatDateTime(e.occurred_at) },
          { header: "Actor", cell: (e) => <>{e.actor?.name ?? "—"}<p className="text-xs text-muted">{e.actor_type}</p></> },
          { header: "Action", cell: (e) => <span className="font-mono text-xs">{e.action}</span> },
          {
            header: "Record",
            cell: (e) => {
              const href = entityHref(e.entity_type, e.entity_id);
              return href ? <EntityLink href={href}>{e.entity_id}</EntityLink> : <span className="text-xs">{e.entity_id ?? "—"}</span>;
            },
          },
          { header: "Outcome", cell: (e) => <StatusBadge status={e.outcome} tone={e.outcome === "success" ? "green" : "red"} /> },
          {
            header: "Details",
            className: "max-w-md break-words text-xs",
            cell: (e) => (
              <>
                {Object.entries(e.details).map(([k, val]) => <p key={k}><span className="text-muted">{k}:</span> {typeof val === "object" ? JSON.stringify(val) : String(val)}</p>)}
                {e.withheld_keys.length > 0 ? <p className="italic text-muted">Withheld: {e.withheld_keys.join(", ")}</p> : null}
              </>
            ),
          },
          { header: "Reference", cell: (e) => <span className="font-mono text-[11px] text-muted">{e.correlation_id?.slice(0, 8) ?? "—"}</span> },
        ]}
      />
      <div className="mt-3 flex gap-4 text-sm">
        {offset > 0 ? <Link className="text-brand hover:underline" href={pageLink(Math.max(0, offset - PAGE))}>Newer</Link> : null}
        {offset + page.items.length < page.total ? <Link className="text-brand hover:underline" href={pageLink(offset + PAGE)}>Older</Link> : null}
      </div>
    </>
  );
}
