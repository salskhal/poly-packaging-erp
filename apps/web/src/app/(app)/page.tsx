import Link from "next/link";
import { Suspense } from "react";
import {
  AlertTriangle,
  Bot,
  Calendar,
  CheckCircle2,
  CheckSquare,
  ClipboardList,
  Clock,
  Cpu,
  Database,
  Layers,
  Plus,
  Receipt,
  ShoppingCart,
  TrendingUp,
} from "lucide-react";
import { AttentionCell } from "@/components/attention";
import { DataTable } from "@/components/data-table";
import {
  ApiErrorState,
  DateText,
  EntityLink,
  Notice,
  PageHeader,
  Section,
  Stat,
  StatusBadge,
  TableSkeleton,
} from "@/components/ui";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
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
      <PageHeader
        title="Overview"
        description="What needs attention today, derived from live business records and scoped to your role."
      />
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
  const perms = new Set(user.permissions);
  const canCreatePr = perms.has("pr:create");
  const canUseAssistant = perms.has("assistant:use");
  const canApprove = perms.has("approval:decide");
  const dbReady = Boolean(ready?.database?.reachable || ready?.status === "ready");
  const ollamaReady = Boolean(ready?.ollama?.reachable);

  return (
    <div className="space-y-6">
      {/* Workspace context & quick actions strip */}
      <Card className="flex flex-col gap-4 p-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <p className="text-sm font-semibold text-foreground" data-testid="overview-name">
              Signed in as {user.full_name} · {ROLE_LABELS[user.role] ?? user.role} · {user.department_code}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1">
              <Calendar className="size-3.5" />
              Business date <DateText value={o.as_of} /> ({o.business_timezone})
            </span>
            <span className="inline-flex items-center gap-1">
              <Database className="size-3.5" />
              PostgreSQL:{" "}
              <strong className={dbReady ? "text-emerald-700" : "text-red-700"}>
                {dbReady ? "Ready" : "Unavailable"}
              </strong>
            </span>
            <span className="inline-flex items-center gap-1">
              <Cpu className="size-3.5" />
              Ollama:{" "}
              <strong className={ollamaReady ? "text-emerald-700" : "text-amber-800"}>
                {ollamaReady ? `Ready (${ready?.ollama?.model ?? "qwen3:8b"})` : "Offline (ERP screens unaffected)"}
              </strong>
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {canCreatePr ? (
            <Button asChild size="sm">
              <Link href="/purchase-requests/new">
                <Plus className="size-3.5" />
                New purchase request
              </Link>
            </Button>
          ) : null}
          {canApprove ? (
            <Button asChild variant="outline" size="sm">
              <Link href="/approvals">
                <CheckSquare className="size-3.5" />
                Approvals
              </Link>
            </Button>
          ) : null}
          {canUseAssistant ? (
            <Button asChild variant="outline" size="sm" className="border-brand/30 text-brand hover:bg-accent hover:text-brand-strong">
              <Link href="/assistant">
                <Bot className="size-3.5" />
                AI Assistant
              </Link>
            </Button>
          ) : null}
        </div>
      </Card>

      {/* KPI Metrics Grid */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {raw ? (
          <Stat
            label="Uncovered shortages"
            value={raw.uncovered.length}
            tone={raw.uncovered.length ? "red" : "default"}
            hint={raw.uncovered.join(", ") || "None"}
            href="/inventory?coverage=BELOW_REORDER_UNCOVERED"
            icon={<AlertTriangle className="size-4" />}
          />
        ) : null}
        {raw ? (
          <Stat
            label="Below reorder level"
            value={raw.below_reorder.length}
            tone={raw.below_reorder.length ? "amber" : "default"}
            hint={`${raw.covered_by_known_inbound.length} covered · ${raw.inbound_unconfirmed.length} unconfirmed`}
            href="/inventory"
            icon={<Layers className="size-4" />}
          />
        ) : null}
        {o.sales ? (
          <Stat
            label="Orders needing attention"
            value={o.sales.requiring_attention}
            tone={o.sales.blocked ? "red" : o.sales.requiring_attention ? "amber" : "default"}
            hint={`${o.sales.blocked} blocked · ${o.sales.delayed} delayed · ${o.sales.at_risk} at risk`}
            href="/sales-orders?attention_only=true"
            icon={<Clock className="size-4" />}
          />
        ) : null}
        {o.purchasing ? (
          <Stat
            label="Pending purchase orders"
            value={o.purchasing.pending_purchase_orders}
            hint={`${o.purchasing.overdue_purchase_orders} overdue · ${o.purchasing.unknown_outstanding_purchase_orders} unknown outstanding`}
            href="/purchase-orders?open_only=true"
            icon={<ShoppingCart className="size-4" />}
          />
        ) : null}
        {o.requests.pending_approvals_assigned_to_me !== null &&
        o.requests.pending_approvals_assigned_to_me !== undefined ? (
          <Stat
            label="Approvals waiting for me"
            value={o.requests.pending_approvals_assigned_to_me}
            tone={o.requests.pending_approvals_assigned_to_me > 0 ? "amber" : "default"}
            hint="Assigned human decisions"
            href="/approvals"
            icon={<CheckSquare className="size-4" />}
          />
        ) : (
          <Stat
            label="My open requests"
            value={o.requests.my_open_requests}
            hint="Purchase requests in progress"
            href="/purchase-requests?mine=true&open_only=true"
            icon={<ClipboardList className="size-4" />}
          />
        )}
        {o.sales_this_month ? (
          <Stat
            label={`Order intake ${o.sales_this_month.month}`}
            value={formatAed(o.sales_this_month.gross_order_intake_aed)}
            hint={`${o.sales_this_month.order_count} orders · ${formatAed(o.sales_this_month.on_hold_value_aed)} on hold · not revenue`}
            icon={<TrendingUp className="size-4" />}
          />
        ) : null}
        {o.receivables ? (
          <Stat
            label="Overdue receivables"
            value={formatAed(o.receivables.overdue_aed)}
            tone="red"
            hint={`${formatAed(o.receivables.outstanding_aed)} outstanding${o.receivables.synthetic ? " · synthetic data" : ""}`}
            href="/receivables"
            icon={<Receipt className="size-4" />}
          />
        ) : null}
      </div>

      {/* Operational tasks table */}
      <Section
        title="My operational tasks"
        description={tasks.ok ? tasks.data.derivation : undefined}
        actions={
          tasks.ok ? (
            <Badge variant={tasks.data.tasks.length > 0 ? "info" : "success"}>
              {tasks.data.tasks.length > 0 ? (
                `${tasks.data.tasks.length} open`
              ) : (
                <>
                  <CheckCircle2 className="size-3" />
                  All clear
                </>
              )}
            </Badge>
          ) : null
        }
      >
        {!tasks.ok ? (
          <ApiErrorState result={tasks} />
        ) : (
          <DataTable
            caption="Operational tasks"
            rows={tasks.data.tasks}
            rowKey={(t) => t.task_id}
            empty="No tasks for you: nothing in the current records needs your action."
            columns={[
              {
                header: "Priority",
                cell: (t) => <StatusBadge status={t.priority} label={t.priority} />,
              },
              {
                header: "Task",
                cell: (t) => (
                  <EntityLink href={`${ENTITY_PATH[t.entity_type] ?? "/"}${t.entity_id}`}>
                    {t.title}
                  </EntityLink>
                ),
              },
              {
                header: "Details",
                className: "max-w-xl text-xs text-muted-foreground",
                cell: (t) => t.detail,
              },
              {
                header: "Why you",
                cell: (t) => <span className="text-xs text-muted-foreground">{t.audience}</span>,
              },
            ]}
          />
        )}
      </Section>

      {/* Attention orders table */}
      {attention.ok ? (
        <Section
          title="Sales orders requiring attention"
          description={`Blocked: ${attention.data.definitions.BLOCKED} Delayed: ${attention.data.definitions.DELAYED}`}
          actions={
            <Badge variant={attention.data.orders.length > 0 ? "warning" : "success"}>
              {attention.data.orders.length} order{attention.data.orders.length === 1 ? "" : "s"}
            </Badge>
          }
        >
          <DataTable
            caption="Sales orders requiring attention"
            rows={attention.data.orders}
            rowKey={(s) => s.so_id}
            empty="No sales order requires attention."
            columns={[
              {
                header: "Order",
                cell: (s) => <EntityLink href={`/sales-orders/${s.so_id}`}>{s.so_id}</EntityLink>,
              },
              { header: "Customer", cell: (s) => s.customer.name },
              {
                header: "Requested delivery",
                cell: (s) => <DateText value={s.requested_delivery} />,
              },
              { header: "Status", cell: (s) => <StatusBadge status={s.status} /> },
              {
                header: "Why",
                className: "max-w-xl",
                cell: (s) => <AttentionCell attention={s.attention} />,
              },
            ]}
          />
        </Section>
      ) : null}

      {o.omitted_sections.length ? (
        <Notice tone="gray">
          Not shown for your role:{" "}
          {o.omitted_sections.map((s) => s.replaceAll("_", " ")).join(", ")}.
        </Notice>
      ) : null}
    </div>
  );
}
