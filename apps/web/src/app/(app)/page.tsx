import { Suspense } from "react";
import { AttentionCell } from "@/components/attention";
import { DataTable } from "@/components/data-table";
import { ApiErrorState, DateText, EntityLink, Notice, PageHeader, Section, Stat, StatusBadge, TableSkeleton } from "@/components/ui";
import type { AttentionReport, Overview, TaskList } from "@/lib/api-types.gen";
import { formatAed } from "@/lib/format";
import { ROLE_LABELS } from "@/lib/navigation";
import { apiGet, getCurrentUser, getReadiness } from "@/lib/server-api";

export const metadata = { title: "Overview" };

const ENTITY_PATH: Record<string, string> = {
  purchase_request: "/purchase-requests/",
  raw_material: "/raw-materials/",
  sales_order: "/sales-orders/",
  purchase_order: "/purchase-orders/",
  customer: "/customers/",
  production_order: "/production-orders?focus=",
};

export default function OverviewPage() {
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader title="Overview" description="What needs attention today, derived from live business records and scoped to your role." />
      <Suspense fallback={<TableSkeleton />}>
        <OverviewContent />
      </Suspense>
    </div>
  );
}

async function OverviewContent() {
  const [user, ov, tasks, attention, ready] = await Promise.all([
    getCurrentUser(),
    apiGet<Overview>("/api/reports/overview"),
    apiGet<TaskList>("/api/reports/tasks"),
    apiGet<AttentionReport>("/api/reports/orders-requiring-attention"),
    getReadiness(),
  ]);
  if (!ov.ok) return <ApiErrorState result={ov} />;
  const o = ov.data;
  const raw = o.inventory?.raw_materials;
  return (
    <div className="space-y-5">
      <p className="text-xs text-muted" data-testid="overview-name">
        Signed in as {user.full_name} · {ROLE_LABELS[user.role] ?? user.role} · {user.department_code} · business date <DateText value={o.as_of} /> ({o.business_timezone})
      </p>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        {raw ? (
          <Stat label="Uncovered shortages" value={raw.uncovered.length} tone={raw.uncovered.length ? "red" : "default"} hint={raw.uncovered.join(", ") || "None"} href="/inventory?coverage=BELOW_REORDER_UNCOVERED" />
        ) : null}
        {raw ? (
          <Stat label="Below reorder level" value={raw.below_reorder.length} hint={`${raw.covered_by_known_inbound.length} covered · ${raw.inbound_unconfirmed.length} unconfirmed`} href="/inventory" />
        ) : null}
        {o.sales ? (
          <Stat label="Orders needing attention" value={o.sales.requiring_attention} tone={o.sales.blocked ? "red" : o.sales.requiring_attention ? "amber" : "default"} hint={`${o.sales.blocked} blocked · ${o.sales.delayed} delayed · ${o.sales.at_risk} at risk`} href="/sales-orders?attention_only=true" />
        ) : null}
        {o.purchasing ? (
          <Stat label="Pending purchase orders" value={o.purchasing.pending_purchase_orders} hint={`${o.purchasing.overdue_purchase_orders} overdue · ${o.purchasing.unknown_outstanding_purchase_orders} with unknown outstanding`} href="/purchase-orders?open_only=true" />
        ) : null}
        {o.requests.pending_approvals_assigned_to_me !== null && o.requests.pending_approvals_assigned_to_me !== undefined ? (
          <Stat label="Approvals waiting for me" value={o.requests.pending_approvals_assigned_to_me} href="/approvals" />
        ) : (
          <Stat label="My open requests" value={o.requests.my_open_requests} href="/purchase-requests?mine=true&open_only=true" />
        )}
        {o.sales_this_month ? (
          <Stat label={`Order intake ${o.sales_this_month.month}`} value={formatAed(o.sales_this_month.gross_order_intake_aed)} hint={`${o.sales_this_month.order_count} orders · ${formatAed(o.sales_this_month.on_hold_value_aed)} on hold · not revenue`} />
        ) : null}
        {o.receivables ? (
          <Stat label="Overdue receivables" value={formatAed(o.receivables.overdue_aed)} tone="red" hint={`${formatAed(o.receivables.outstanding_aed)} outstanding${o.receivables.synthetic ? " · synthetic data" : ""}`} href="/receivables" />
        ) : null}
      </div>

      <Section title="My operational tasks" description={tasks.ok ? tasks.data.derivation : undefined}>
        {!tasks.ok ? (
          <ApiErrorState result={tasks} />
        ) : (
          <DataTable
            caption="Operational tasks"
            rows={tasks.data.tasks}
            rowKey={(t) => t.task_id}
            empty="No tasks for you: nothing in the current records needs your action."
            columns={[
              { header: "Priority", cell: (t) => <StatusBadge status={t.priority} label={t.priority} /> },
              { header: "Task", cell: (t) => <EntityLink href={`${ENTITY_PATH[t.entity_type] ?? "/"}${t.entity_id}`}>{t.title}</EntityLink> },
              { header: "Details", className: "max-w-xl text-xs text-muted", cell: (t) => t.detail },
              { header: "Why you", cell: (t) => <span className="text-xs text-muted">{t.audience}</span> },
            ]}
          />
        )}
      </Section>

      {attention.ok ? (
        <Section title="Sales orders requiring attention" description={`Blocked: ${attention.data.definitions.BLOCKED} Delayed: ${attention.data.definitions.DELAYED}`}>
          <DataTable
            caption="Sales orders requiring attention"
            rows={attention.data.orders}
            rowKey={(s) => s.so_id}
            empty="No sales order requires attention."
            columns={[
              { header: "Order", cell: (s) => <EntityLink href={`/sales-orders/${s.so_id}`}>{s.so_id}</EntityLink> },
              { header: "Customer", cell: (s) => s.customer.name },
              { header: "Requested delivery", cell: (s) => <DateText value={s.requested_delivery} /> },
              { header: "Status", cell: (s) => <StatusBadge status={s.status} /> },
              { header: "Why", className: "max-w-xl", cell: (s) => <AttentionCell attention={s.attention} /> },
            ]}
          />
        </Section>
      ) : null}

      {o.omitted_sections.length ? (
        <Notice tone="gray">Not shown for your role: {o.omitted_sections.map((s) => s.replaceAll("_", " ")).join(", ")}.</Notice>
      ) : null}
      <p className="text-xs text-muted">
        System: database {ready?.database?.reachable ? "ready" : ready?.status === "ready" ? "ready" : "unavailable"} · AI model service{" "}
        {ready?.ollama?.reachable ? `reachable (${ready.ollama.model})` : "not reachable (assistant arrives in M4)"}
      </p>
    </div>
  );
}
