export function ShellSkeleton() {
  return (
    <div className="flex min-h-svh bg-background" aria-busy="true" aria-live="polite">
      <aside className="sticky top-0 hidden h-svh w-64 shrink-0 flex-col border-r border-border bg-surface md:flex">
        <div className="flex h-14 items-center gap-2.5 border-b border-border px-4">
          <div className="size-8 animate-pulse rounded-lg bg-border/70" />
          <div className="space-y-1.5">
            <div className="h-3.5 w-28 animate-pulse rounded bg-border/70" />
            <div className="h-2.5 w-20 animate-pulse rounded bg-border/50" />
          </div>
        </div>
        <div className="space-y-2 p-3">
          {Array.from({ length: 8 }, (_, i) => (
            <div key={i} className="h-8 animate-pulse rounded-md bg-border/50" />
          ))}
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="sticky top-0 h-14 border-b border-border bg-surface" />
        <div className="space-y-4 p-6">
          <div className="h-7 w-48 animate-pulse rounded bg-border/70" />
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {Array.from({ length: 4 }, (_, i) => (
              <div key={i} className="h-24 animate-pulse rounded-xl bg-border/50" />
            ))}
          </div>
          <p className="text-xs text-muted-foreground">Loading your workspace…</p>
        </div>
      </div>
    </div>
  );
}
