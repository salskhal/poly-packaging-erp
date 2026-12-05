import { Suspense } from "react";
import { AssistantWorkspace } from "@/components/assistant-workspace";
import { ApiErrorState, PageHeader, TableSkeleton } from "@/components/ui";
import type {
  AssistantStatusOut,
  DocumentListOut,
  SampleEmailListOut,
} from "@/lib/api-types.gen";
import { apiGet, getCurrentUser } from "@/lib/server-api";

export const metadata = { title: "AI Assistant" };

export default function AssistantPage() {
  return (
    <div className="mx-auto max-w-7xl">
      <PageHeader
        title="AI Assistant"
        description="Governed conversational assistant using LangGraph and local Ollama (qwen3:8b) over deterministic ERP services. Human confirmation is required for every purchase request; approvals stay strictly human-only."
      />
      <Suspense fallback={<TableSkeleton />}>
        <AssistantContent />
      </Suspense>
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

  if (!statusRes.ok) return <ApiErrorState result={statusRes} />;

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
