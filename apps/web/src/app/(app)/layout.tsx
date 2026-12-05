import { Suspense } from "react";
import { AppShell } from "@/components/app-shell";
import { ShellSkeleton } from "@/components/shell-skeleton";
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
    <AppShell
      items={navFor(user.permissions)}
      user={{
        fullName: user.full_name,
        roleLabel: ROLE_LABELS[user.role] ?? user.role,
        employeeId: user.employee_id,
        departmentCode: user.department_code,
        canUseAssistant: user.permissions.includes("assistant:use"),
      }}
    >
      {children}
    </AppShell>
  );
}
