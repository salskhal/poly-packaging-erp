// Shared presentational components (server-rendered; no client JavaScript).
import Link from "next/link";
import type { ReactNode } from "react";
import { ArrowUpRight } from "lucide-react";
import { formatAed, formatDate, formatQty } from "@/lib/format";
import type { ApiResult } from "@/lib/server-api";
import { cn } from "@/lib/utils";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "./ui/card";

export function PageHeader({
  title,
  description,
  children,
}: {
  title: string;
  description?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-foreground">{title}</h1>
        {description ? (
          <p className="mt-1 max-w-3xl text-sm text-muted-foreground">{description}</p>
        ) : null}
      </div>
      {children ? <div className="flex flex-wrap items-center gap-2">{children}</div> : null}
    </div>
  );
}

export function Section({
  title,
  description,
  children,
  actions,
}: {
  title: string;
  description?: ReactNode;
  children: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <Card className="overflow-hidden">
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-2 bg-surface">
        <div className="space-y-0.5">
          <CardTitle>{title}</CardTitle>
          {description ? <CardDescription>{description}</CardDescription> : null}
        </div>
        {actions ? <div className="flex items-center gap-2">{actions}</div> : null}
      </CardHeader>
      <CardContent className="p-4 md:p-5">{children}</CardContent>
    </Card>
  );
}

type Tone = "green" | "red" | "amber" | "blue" | "gray" | "orange";
const TONES: Record<Tone, string> = {
  green: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  red: "bg-red-50 text-red-800 ring-red-200",
  amber: "bg-amber-50 text-amber-900 ring-amber-200",
  orange: "bg-orange-50 text-orange-800 ring-orange-200",
  blue: "bg-blue-50 text-blue-800 ring-blue-200",
  gray: "bg-slate-100 text-slate-700 ring-slate-200",
};

const STATUS_TONES: Record<string, Tone> = {
  Active: "green",
  Inactive: "gray",
  "On Hold": "red",
  Open: "blue",
  "Partially Received": "amber",
  Received: "green",
  Cancelled: "gray",
  "Pending Manager Approval": "amber",
  "Pending Finance Approval": "amber",
  "Pending Senior Approval": "amber",
  "Approval Blocked": "red",
  Approved: "green",
  Rejected: "red",
  Pending: "amber",
  Waiting: "gray",
  Blocked: "red",
  "In Production": "blue",
  "Pending Inventory": "amber",
  "Ready to Dispatch": "green",
  Released: "green",
  Dispatched: "gray",
  Planned: "gray",
  "In Progress": "blue",
  Completed: "green",
  "Partially Paid": "amber",
  Paid: "green",
  Void: "gray",
  SUFFICIENT: "green",
  BELOW_REORDER_UNCOVERED: "red",
  BELOW_REORDER_COVERED_BY_INBOUND: "blue",
  BELOW_REORDER_INBOUND_UNCONFIRMED: "amber",
  BLOCKED: "red",
  DELAYED: "orange",
  AT_RISK: "amber",
  NONE: "green",
  high: "red",
  normal: "blue",
  low: "gray",
};

const LABELS: Record<string, string> = {
  SUFFICIENT: "Sufficient",
  BELOW_REORDER_UNCOVERED: "Shortage – uncovered",
  BELOW_REORDER_COVERED_BY_INBOUND: "Shortage – covered by inbound PO",
  BELOW_REORDER_INBOUND_UNCONFIRMED: "Shortage – inbound unconfirmed",
  BLOCKED: "Blocked",
  DELAYED: "Delayed",
  AT_RISK: "At risk",
  NONE: "No issues",
};

export function StatusBadge({
  status,
  tone,
  label,
}: {
  status: string;
  tone?: Tone;
  label?: string;
}) {
  const t = tone ?? STATUS_TONES[status] ?? "gray";
  return (
    <span
      className={cn(
        "inline-flex items-center whitespace-nowrap rounded-md px-2 py-0.5 text-xs font-medium ring-1 ring-inset",
        TONES[t],
      )}
    >
      {label ?? LABELS[status] ?? status}
    </span>
  );
}

export function Restricted({ what = "Restricted" }: { what?: string }) {
  return (
    <span className="text-xs italic text-muted-foreground" title="Not available for your role">
      {what}
    </span>
  );
}

export function Money({ value }: { value: string | null | undefined }) {
  if (value === null || value === undefined) return <Restricted />;
  return <span className="tabular-nums font-medium">{formatAed(value)}</span>;
}

export function Qty({
  value,
  unit,
  unknown = "Unknown",
}: {
  value: string | null | undefined;
  unit?: string | null;
  unknown?: string;
}) {
  if (value === null || value === undefined)
    return <span className="text-xs font-medium text-amber-800">{unknown}</span>;
  return <span className="tabular-nums">{formatQty(value, unit)}</span>;
}

export function DateText({ value }: { value: string | null | undefined }) {
  return <span className="whitespace-nowrap tabular-nums">{formatDate(value)}</span>;
}

export function EntityLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} className="font-medium text-brand hover:underline underline-offset-2">
      {children}
    </Link>
  );
}

export function Notice({
  tone = "blue",
  title,
  children,
}: {
  tone?: "blue" | "amber" | "gray";
  title?: string;
  children: ReactNode;
}) {
  const cls = {
    blue: "border-blue-200 bg-blue-50/80 text-blue-950",
    amber: "border-amber-200 bg-amber-50/80 text-amber-950",
    gray: "border-border bg-muted-bg/60 text-muted-foreground",
  }[tone];
  return (
    <div role="note" className={cn("rounded-lg border px-3.5 py-2.5 text-sm", cls)}>
      {title ? <p className="font-semibold">{title}</p> : null}
      <div className={title ? "mt-0.5 text-xs leading-relaxed" : "text-xs leading-relaxed"}>
        {children}
      </div>
    </div>
  );
}

export function EmptyState({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-lg border border-dashed border-border bg-muted-bg/30 px-4 py-8 text-center text-sm text-muted-foreground">
      {children}
    </p>
  );
}

export function ApiErrorState({ result }: { result: Extract<ApiResult<unknown>, { ok: false }> }) {
  if (result.status === 403) {
    return (
      <Notice tone="amber" title="You do not have access to this information">
        Your role does not include this data. The server enforces this for every request.
      </Notice>
    );
  }
  if (result.status === 404) {
    return (
      <Notice tone="gray" title="Not found">
        {result.message}
      </Notice>
    );
  }
  return (
    <div
      role="alert"
      className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
    >
      <p className="font-semibold">The data could not be loaded</p>
      <p className="mt-0.5 text-xs">{result.message}</p>
      {result.correlationId ? (
        <p className="mt-1 font-mono text-[11px] opacity-80">Reference: {result.correlationId}</p>
      ) : null}
    </div>
  );
}

export function KeyValues({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-2.5 text-sm sm:grid-cols-[12rem_1fr]">
      {items.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted-foreground">{k}</dt>
          <dd className="font-medium text-foreground">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Stat({
  label,
  value,
  hint,
  href,
  tone,
  icon,
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  href?: string;
  tone?: "red" | "amber" | "default";
  icon?: ReactNode;
}) {
  const accent =
    tone === "red"
      ? "border-l-red-500"
      : tone === "amber"
        ? "border-l-amber-500"
        : "border-l-brand";
  const valueColor =
    tone === "red"
      ? "text-red-700"
      : tone === "amber"
        ? "text-amber-800"
        : "text-foreground";
  const iconTone =
    tone === "red"
      ? "bg-red-50 text-red-700"
      : tone === "amber"
        ? "bg-amber-50 text-amber-800"
        : "bg-accent text-brand";

  const body = (
    <Card
      className={cn(
        "group relative h-full border-l-4 p-4 transition-all",
        accent,
        href && "hover:border-brand/50 hover:shadow-sm",
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
          {label}
        </p>
        <div className="flex items-center gap-1">
          {icon ? (
            <span className={cn("flex size-7 items-center justify-center rounded-md", iconTone)}>
              {icon}
            </span>
          ) : null}
          {href ? (
            <ArrowUpRight className="size-3.5 text-muted-foreground/60 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-brand" />
          ) : null}
        </div>
      </div>
      <p className={cn("mt-2 text-2xl font-bold tracking-tight tabular-nums", valueColor)}>
        {value}
      </p>
      {hint ? <p className="mt-1.5 text-xs leading-snug text-muted-foreground">{hint}</p> : null}
    </Card>
  );
  return href ? (
    <Link href={href} className="block h-full outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-xl">
      {body}
    </Link>
  ) : (
    body
  );
}

export function TableSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading" className="space-y-2.5">
      {Array.from({ length: 5 }, (_, i) => (
        <div key={i} className="h-9 animate-pulse rounded-lg bg-border/60" />
      ))}
    </div>
  );
}
