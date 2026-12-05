import { Suspense } from "react";
import { AssistantWorkspace } from "@/components/assistant-workspace";
import { ApiErrorState } from "@/components/ui";
import type {
  AssistantStatusOut,
  DocumentListOut,
  SampleEmailListOut,
} from "@/lib/api-types.gen";
import { apiGet, getCurrentUser } from "@/lib/server-api";

export const metadata = { title: "AI Assistant" };

export default function AssistantPage() {
  return (
    <Suspense fallback={<AssistantSkeleton />}>
      <AssistantContent />
    </Suspense>
  );
}

function AssistantSkeleton() {
  return (
    <div
      aria-busy="true"
      aria-label="Loading AI Assistant"
      className="flex h-[calc(100dvh-3.5rem)] flex-col bg-background p-6"
    >
      <div className="h-12 w-full animate-pulse rounded-xl bg-border/60" />
      <div className="mt-4 flex-1 animate-pulse rounded-xl bg-border/40" />
      <div className="mt-4 h-24 w-full animate-pulse rounded-2xl bg-border/60" />
    </div>
  );
}

async function AssistantContent() {
  const user = await getCurrentUser();
  const canCreatePr = user.permissions.includes("pr:create");
  const canReadDocs = user.permissions.includes("docs:read");

  const [statusRes, emailsRes, docsRes] = await Promise.all([
    apiGet<AssistantStatusOut>("/api/assistant/status"),
    canCreatePr
      ? apiGet<SampleEmailListOut>("/api/assistant/sample-emails")
      : Promise.resolve(null),
    canReadDocs
      ? apiGet<DocumentListOut>("/api/assistant/documents")
      : Promise.resolve(null),
  ]);

  if (!statusRes.ok) {
    return (
      <div className="mx-auto max-w-3xl p-6">
        <ApiErrorState result={statusRes} />
      </div>
    );
  }

  return (
    <AssistantWorkspace
      userName={user.full_name}
      userRole={user.role}
      permissions={user.permissions}
      status={statusRes.data}
      sampleEmails={emailsRes && emailsRes.ok ? emailsRes.data : null}
      policyDocs={docsRes && docsRes.ok ? docsRes.data : null}
    />
  );
}
