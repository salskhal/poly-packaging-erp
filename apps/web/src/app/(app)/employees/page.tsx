import { Suspense } from "react";
import { DataTable, ResultCount } from "@/components/data-table";
import { FilterBar, pickParams } from "@/components/filter-bar";
import { ApiErrorState, PageHeader, StatusBadge, TableSkeleton } from "@/components/ui";
import type { PageEmployeeOut } from "@/lib/api-types.gen";
import { ROLE_LABELS } from "@/lib/navigation";
import type { SearchParams } from "@/lib/page";
import { apiGet, qs } from "@/lib/server-api";

export const metadata = { title: "Employees" };

export default function EmployeesPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Employees" description="Staff directory. Sign-in account status is visible to administrators only; credentials and session data are never returned." />
      <Suspense fallback={<TableSkeleton />}>
        <Content searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Content({ searchParams }: { searchParams: SearchParams }) {
  const v = pickParams(await searchParams, ["q", "department"]);
  const res = await apiGet<PageEmployeeOut>(`/api/employees${qs({ q: v.q, department: v.department, limit: 200 })}`);
  if (!res.ok) return <ApiErrorState result={res} />;
  const showAccount = res.data.items.some((e) => e.account !== null);
  return (
    <>
      <FilterBar
        action="/employees"
        values={v}
        search="ID, name or email"
        selects={[{ name: "department", label: "Department", options: ["PRODUCTION", "PROCUREMENT", "FINANCE", "IT", "SALES"].map((d) => ({ value: d, label: d.charAt(0) + d.slice(1).toLowerCase() })) }]}
      />
      <ResultCount shown={res.data.items.length} total={res.data.total} />
      <DataTable
        caption="Employees"
        rows={res.data.items}
        rowKey={(e) => e.employee_id}
        empty="No employees match."
        columns={[
          { header: "Employee", cell: (e) => <span className="font-medium">{e.employee_id}</span> },
          { header: "Name", cell: (e) => e.full_name },
          { header: "Department", cell: (e) => e.department_name },
          { header: "Source role", cell: (e) => e.source_role ?? "—" },
          { header: "Application role", cell: (e) => ROLE_LABELS[e.app_role] ?? e.app_role },
          { header: "Email", cell: (e) => e.email },
          { header: "Status", cell: (e) => <StatusBadge status={e.status} /> },
          ...(showAccount
            ? [{ header: "Sign-in account", cell: (e: (typeof res.data.items)[number]) => (e.account?.has_account ? (e.account.account_active ? "Active" : "Disabled") : "None") }]
            : []),
        ]}
      />
    </>
  );
}
