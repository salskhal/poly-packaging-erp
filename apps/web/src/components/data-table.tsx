// One generic, server-rendered table for every list page.
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";
import { EmptyState } from "./ui";

export type Column<T> = {
  header: string;
  cell: (row: T) => ReactNode;
  align?: "left" | "right";
  className?: string;
};

export function DataTable<T>({
  columns,
  rows,
  rowKey,
  empty = "No records match.",
  caption,
}: {
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  empty?: ReactNode;
  caption?: string;
}) {
  if (rows.length === 0) return <EmptyState>{empty}</EmptyState>;
  return (
    <div className="overflow-x-auto rounded-lg border border-border bg-surface">
      <table className="min-w-full text-sm">
        {caption ? <caption className="sr-only">{caption}</caption> : null}
        <thead className="border-b border-border bg-muted-bg/70 text-left text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
          <tr>
            {columns.map((c) => (
              <th
                key={c.header}
                scope="col"
                className={cn("px-3.5 py-2.5", c.align === "right" && "text-right")}
              >
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border/80">
          {rows.map((row) => (
            <tr key={rowKey(row)} className="align-top transition-colors hover:bg-accent/30">
              {columns.map((c) => (
                <td
                  key={c.header}
                  className={cn("px-3.5 py-2.5", c.align === "right" && "text-right", c.className)}
                >
                  {c.cell(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ResultCount({
  shown,
  total,
  restricted,
}: {
  shown: number;
  total: number;
  restricted?: string[];
}) {
  return (
    <p className="mb-2.5 text-xs text-muted-foreground">
      Showing <strong className="font-semibold text-foreground">{shown}</strong> of{" "}
      <strong className="font-semibold text-foreground">{total}</strong>
      {restricted && restricted.length > 0
        ? ` · Withheld for your role: ${restricted.join(", ")}`
        : ""}
    </p>
  );
}
