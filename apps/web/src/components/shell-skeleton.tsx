export function ShellSkeleton() {
  return (
    <div className="flex min-h-screen" aria-busy="true" aria-live="polite">
      <aside className="hidden w-60 shrink-0 border-r border-border bg-surface md:block" />
      <div className="flex-1">
        <div className="h-14 border-b border-border bg-surface" />
        <p className="p-6 text-sm text-muted">Loading your workspace…</p>
      </div>
    </div>
  );
}
