import { Suspense } from "react";
import { LogoutButton } from "@/components/logout-button";
import { ShellSkeleton } from "@/components/shell-skeleton";
import { Sidebar } from "@/components/sidebar";
import { ROLE_LABELS, navFor } from "@/lib/navigation";
import { getCurrentUser } from "@/lib/server-api";

// The session is read at request time, so the authenticated shell streams in
// behind a Suspense boundary (Cache Components pattern).
export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<ShellSkeleton />}>
      <AuthenticatedShell>{children}</AuthenticatedShell>
    </Suspense>
  );
}

async function AuthenticatedShell({ children }: { children: React.ReactNode }) {
  const user = await getCurrentUser(); // redirects to /login when not authenticated
  return (
    <div className="flex min-h-screen">
      <aside className="hidden w-60 shrink-0 border-r border-border bg-surface md:block">
        <div className="flex h-14 items-center border-b border-border px-5">
          <span className="text-sm font-semibold tracking-tight text-brand">Poly Packaging ERP</span>
        </div>
        <Sidebar items={navFor(user.permissions)} />
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 items-center justify-between border-b border-border bg-surface px-6">
          <span className="text-sm text-muted md:hidden">Poly Packaging ERP</span>
          <div className="ml-auto flex items-center gap-4">
            <div className="text-right" data-testid="current-user">
              <p className="text-sm font-medium">{user.full_name}</p>
              <p className="text-xs text-muted">
                {ROLE_LABELS[user.role] ?? user.role} · {user.employee_id}
              </p>
            </div>
            <LogoutButton />
          </div>
        </header>
        <main className="flex-1 p-6">{children}</main>
      </div>
    </div>
  );
}
