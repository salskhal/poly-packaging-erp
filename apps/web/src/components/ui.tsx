// Shared presentational components (server-rendered; no client JavaScript).
import Link from "next/link";
import type { ReactNode } from "react";
import { formatAed, formatDate, formatQty } from "@/lib/format";
import type { ApiResult } from "@/lib/server-api";

export function PageHeader({ title, description, children }: { title: string; description?: ReactNode; children?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold">{title}</h1>
        {description ? <p className="mt-0.5 max-w-3xl text-sm text-muted">{description}</p> : null}
      </div>
      {children}
    </div>
  );
}

export function Section({ title, description, children, actions }: { title: string; description?: ReactNode; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="rounded-lg border border-border bg-surface">
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-border px-4 py-3">
        <div>
          <h2 className="text-sm font-semibold">{title}</h2>
          {description ? <p className="mt-0.5 text-xs text-muted">{description}</p> : null}
        </div>
        {actions}
      </div>
      <div className="p-4">{children}</div>
    </section>
  );
}

type Tone = "green" | "red" | "amber" | "blue" | "gray" | "orange";
const TONES: Record<Tone, string> = {
  green: "bg-green-50 text-green-800 ring-green-200",
  red: "bg-red-50 text-red-800 ring-red-200",
  amber: "bg-amber-50 text-amber-900 ring-amber-200",
  orange: "bg-orange-50 text-orange-800 ring-orange-200",
  blue: "bg-blue-50 text-blue-800 ring-blue-200",
  gray: "bg-gray-100 text-gray-700 ring-gray-200",
};

const STATUS_TONES: Record<string, Tone> = {
  Active: "green", Inactive: "gray", "On Hold": "red", Open: "blue", "Partially Received": "amber",
  Received: "green", Cancelled: "gray", "Pending Manager Approval": "amber",
  "Pending Finance Approval": "amber", "Pending Senior Approval": "amber", "Approval Blocked": "red",
  Approved: "green", Rejected: "red", Pending: "amber", Waiting: "gray", Blocked: "red",
  "In Production": "blue", "Pending Inventory": "amber", "Ready to Dispatch": "green",
  Released: "green", Dispatched: "gray", Planned: "gray", "In Progress": "blue", Completed: "green",
  "Partially Paid": "amber", Paid: "green", Void: "gray",
  SUFFICIENT: "green", BELOW_REORDER_UNCOVERED: "red", BELOW_REORDER_COVERED_BY_INBOUND: "blue",
  BELOW_REORDER_INBOUND_UNCONFIRMED: "amber", BLOCKED: "red", DELAYED: "orange", AT_RISK: "amber",
  NONE: "green", high: "red", normal: "blue", low: "gray",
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

export function StatusBadge({ status, tone, label }: { status: string; tone?: Tone; label?: string }) {
  const t = tone ?? STATUS_TONES[status] ?? "gray";
  return (
    <span className={`inline-flex items-center whitespace-nowrap rounded px-1.5 py-0.5 text-xs font-medium ring-1 ring-inset ${TONES[t]}`}>
      {label ?? LABELS[status] ?? status}
    </span>
  );
}

export function Restricted({ what = "Restricted" }: { what?: string }) {
  return (
    <span className="text-xs italic text-muted" title="Not available for your role">
      {what}
    </span>
  );
}

export function Money({ value }: { value: string | null | undefined }) {
  if (value === null || value === undefined) return <Restricted />;
  return <span className="tabular-nums">{formatAed(value)}</span>;
}

export function Qty({ value, unit, unknown = "Unknown" }: { value: string | null | undefined; unit?: string | null; unknown?: string }) {
  if (value === null || value === undefined) return <span className="text-xs font-medium text-amber-800">{unknown}</span>;
  return <span className="tabular-nums">{formatQty(value, unit)}</span>;
}

export function DateText({ value }: { value: string | null | undefined }) {
  return <span className="whitespace-nowrap">{formatDate(value)}</span>;
}

export function EntityLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} className="font-medium text-brand hover:underline">
      {children}
    </Link>
  );
}

export function Notice({ tone = "blue", title, children }: { tone?: "blue" | "amber" | "gray"; title?: string; children: ReactNode }) {
  const cls = {
    blue: "border-blue-200 bg-blue-50 text-blue-900",
    amber: "border-amber-200 bg-amber-50 text-amber-900",
    gray: "border-border bg-background text-muted",
  }[tone];
  return (
    <div role="note" className={`rounded-md border px-3 py-2 text-sm ${cls}`}>
      {title ? <p className="font-semibold">{title}</p> : null}
      <div className={title ? "mt-0.5" : ""}>{children}</div>
    </div>
  );
}

export function EmptyState({ children }: { children: ReactNode }) {
  return <p className="rounded-md border border-dashed border-border px-4 py-6 text-center text-sm text-muted">{children}</p>;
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
    return <Notice tone="gray" title="Not found">{result.message}</Notice>;
  }
  return (
    <div role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
      <p className="font-semibold">The data could not be loaded</p>
      <p>{result.message}</p>
      {result.correlationId ? <p className="mt-1 font-mono text-xs">Reference: {result.correlationId}</p> : null}
    </div>
  );
}

export function KeyValues({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-2 text-sm sm:grid-cols-[12rem_1fr]">
      {items.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted">{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Stat({ label, value, hint, href, tone }: { label: string; value: ReactNode; hint?: ReactNode; href?: string; tone?: "red" | "amber" | "default" }) {
  const color = tone === "red" ? "text-red-700" : tone === "amber" ? "text-amber-800" : "text-foreground";
  const body = (
    <div className="rounded-lg border border-border bg-surface p-4 transition-colors hover:border-brand/40">
      <p className="text-xs font-medium uppercase tracking-wide text-muted">{label}</p>
      <p className={`mt-1 text-2xl font-semibold tabular-nums ${color}`}>{value}</p>
      {hint ? <p className="mt-1 text-xs text-muted">{hint}</p> : null}
    </div>
  );
  return href ? <Link href={href}>{body}</Link> : body;
}

export function TableSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading" className="space-y-2">
      {Array.from({ length: 5 }, (_, i) => (
        <div key={i} className="h-8 animate-pulse rounded bg-border/60" />
      ))}
    </div>
  );
}
