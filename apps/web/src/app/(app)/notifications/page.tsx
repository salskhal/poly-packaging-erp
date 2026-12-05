import { Suspense } from "react";
import { DataTable } from "@/components/data-table";
import { FilterBar, pickParams } from "@/components/filter-bar";
import { MarkRead } from "@/components/mark-read";
import { ApiErrorState, EntityLink, Notice, PageHeader, Section, StatusBadge, TableSkeleton } from "@/components/ui";
import type { NotificationList } from "@/lib/api-types.gen";
import { formatDateTime, titleCase } from "@/lib/format";
import { entityHref } from "@/lib/links";
import type { SearchParams } from "@/lib/page";
import { apiGet, qs } from "@/lib/server-api";

export const metadata = { title: "Notifications" };

export default function NotificationsPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Notifications" description="Your own in-application notifications." />
      <Suspense fallback={<TableSkeleton />}>
        <Content searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

function RecordLink({ type, id }: { type: string | null; id: string | null }) {
  const href = entityHref(type, id);
  return href ? <EntityLink href={href}>{id}</EntityLink> : <>{id ?? "—"}</>;
}

async function Content({ searchParams }: { searchParams: SearchParams }) {
  const v = pickParams(await searchParams, ["unread_only"]);
  const res = await apiGet<NotificationList>(`/api/notifications${qs({ unread_only: v.unread_only === "true", limit: 100 })}`);
  if (!res.ok) return <ApiErrorState result={res} />;
  const list = res.data;
  return (
    <div className="space-y-5">
      <Notice tone="amber" title="Email and Teams are simulated">{list.integration_notice}</Notice>
      <Section title="In application" description={`${list.unread} unread`}>
        <FilterBar action="/notifications" values={v} toggles={[{ name: "unread_only", label: "Unread only" }]} />
        <DataTable
          caption="Notifications"
          rows={list.items}
          rowKey={(n) => String(n.notification_id)}
          empty="You have no notifications."
          columns={[
            { header: "Notification", className: "max-w-lg", cell: (n) => <><p className={n.read_at ? "" : "font-semibold"}>{n.title}</p>{n.body ? <p className="text-xs text-muted">{n.body}</p> : null}</> },
            { header: "Record", cell: (n) => <RecordLink type={n.entity_type} id={n.entity_id} /> },
            { header: "Received", cell: (n) => formatDateTime(n.created_at) },
            { header: "Read", cell: (n) => (n.read_at ? <span className="text-xs text-muted">{formatDateTime(n.read_at)}</span> : <MarkRead id={n.notification_id} />) },
          ]}
        />
      </Section>
      <Section title="Simulated outbox" description="What would have been sent to you. Nothing leaves this application.">
        <DataTable
          caption="Simulated outbox"
          rows={list.simulated_outbox}
          rowKey={(m) => String(m.message_id)}
          empty="No simulated messages."
          columns={[
            { header: "Channel", cell: (m) => `${titleCase(m.channel)} (simulated)` },
            { header: "Subject", cell: (m) => m.subject ?? "—" },
            { header: "Status", cell: (m) => <StatusBadge status={m.status} tone="gray" label="Simulated – not delivered" /> },
            { header: "Record", cell: (m) => <RecordLink type={m.entity_type} id={m.entity_id} /> },
            { header: "Created", cell: (m) => formatDateTime(m.created_at) },
          ]}
        />
      </Section>
    </div>
  );
}
