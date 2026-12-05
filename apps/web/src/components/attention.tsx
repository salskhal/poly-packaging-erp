import type { Attention } from "@/lib/api-types.gen";
import { StatusBadge } from "./ui";

const CATEGORY_LABEL: Record<string, string> = { BLOCKED: "Blocked", DELAYED: "Delayed", AT_RISK: "At risk" };

/** Attention level plus every recorded reason (blocked and overdue shown separately). */
export function AttentionCell({ attention, full = false }: { attention: Attention; full?: boolean }) {
  if (!attention.requires_attention) return <StatusBadge status="NONE" />;
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap gap-1">
        {attention.is_blocked ? <StatusBadge status="BLOCKED" /> : null}
        {attention.is_overdue ? <StatusBadge status="Overdue" tone="orange" /> : null}
        {!attention.is_blocked && !attention.is_overdue ? <StatusBadge status={attention.level} /> : null}
      </div>
      <ul className={`space-y-0.5 text-xs ${full ? "" : "text-muted"}`}>
        {attention.reasons.map((r) => (
          <li key={r.code + r.message}>
            <span className="font-medium">{CATEGORY_LABEL[r.category]}:</span> {r.message}
          </li>
        ))}
      </ul>
    </div>
  );
}
