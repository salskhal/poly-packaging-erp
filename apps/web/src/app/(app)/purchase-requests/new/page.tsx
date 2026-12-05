import { Suspense } from "react";
import { NewRequestForm } from "@/components/new-request-form";
import { ApiErrorState, Notice, PageHeader, TableSkeleton } from "@/components/ui";
import type { PageRawMaterialOut, PageVendorOut } from "@/lib/api-types.gen";
import { apiGet, getCurrentUser } from "@/lib/server-api";

export const metadata = { title: "New purchase request" };

export default function NewPurchaseRequestPage() {
  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader title="New purchase request" description="You are recorded as the requester. The server calculates the value and decides the approval route." />
      <Suspense fallback={<TableSkeleton />}>
        <Content />
      </Suspense>
    </div>
  );
}

async function Content() {
  const user = await getCurrentUser();
  if (!user.permissions.includes("pr:create")) {
    return <Notice tone="amber" title="You cannot raise purchase requests">Your role does not include this action. The server enforces this for every request.</Notice>;
  }
  const [materials, vendors] = await Promise.all([
    apiGet<PageRawMaterialOut>("/api/raw-materials?limit=200"),
    apiGet<PageVendorOut>("/api/vendors?limit=200"),
  ]);
  if (!materials.ok) return <ApiErrorState result={materials} />;
  if (!vendors.ok) return <ApiErrorState result={vendors} />;
  return <NewRequestForm materials={materials.data.items} vendors={vendors.data.items} />;
}
