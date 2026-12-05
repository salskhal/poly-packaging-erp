"use client";

import { useEffect, useRef, useState } from "react";
import type {
  AssistantMessageOut,
  AssistantStatusOut,
  ConversationOut,
  DocumentListOut,
  DraftActionResult,
  PurchaseRequestDraftOut,
  SampleEmailListOut,
} from "@/lib/api-types.gen";
import { apiPost } from "@/lib/client-api";
import {
  CapabilityBadge,
  DraftConfirmationCard,
  ExecutionTimeline,
  PolicyRefList,
  RecordRefChips,
  ToolResultCard,
} from "./assistant-cards";
import { Button, ErrorBox, type CommandError } from "./command";

type Props = {
  userName: string;
  userRole: string;
  permissions: string[];
  status: AssistantStatusOut;
  sampleEmails: SampleEmailListOut | null;
  policyDocs: DocumentListOut | null;
};

const SUGGESTIONS: Array<{
  group: string;
  label: string;
  prompt: string;
  permission?: string;
}> = [
  { group: "BI", label: "Current inventory", prompt: "What is our current inventory?", permission: "inventory:read" },
  { group: "BI", label: "Low-stock materials (TS01)", prompt: "Which raw materials are running low?", permission: "inventory:read" },
  { group: "BI", label: "Pending purchase orders", prompt: "What purchase orders are currently pending?", permission: "po:read" },
  { group: "BI", label: "Sales this month", prompt: "What are our sales this month?", permission: "commercial:read" },
  { group: "BI", label: "Delayed or blocked orders (TS05)", prompt: "Which sales orders are delayed or blocked?", permission: "sales:read" },
  { group: "BI", label: "Outstanding customer payments (TS06)", prompt: "Which customers have outstanding payments?" },
  { group: "Procurement", label: "Check vendor status", prompt: "Is Eastern Additives Co. an active vendor?", permission: "catalog:read" },
  { group: "Procurement", label: "Prepare purchase request", prompt: "Prepare a purchase request for 1,500 kg of BOPP Film 20 Micron from PolyResin Trading FZE.", permission: "pr:create" },
  { group: "Operations", label: "Pending operational tasks", prompt: "Summarise my pending operational tasks." },
  { group: "Operations", label: "Approval policy (> AED 100k)", prompt: "What is the company policy for purchase approvals above AED 100,000?", permission: "docs:read" },
];

async function parseError(res: Response): Promise<CommandError> {
  let e: { code?: string; message?: string; details?: unknown; correlation_id?: string } = {};
  try {
    e = ((await res.json()) as { error?: typeof e }).error ?? {};
  } catch {
    /* non-JSON */
  }
  return {
    status: res.status,
    code: e.code ?? `HTTP_${res.status}`,
    message: e.message ?? `Request failed (HTTP ${res.status}).`,
    details: e.details && !Array.isArray(e.details) ? (e.details as Record<string, unknown>) : undefined,
    correlationId: e.correlation_id,
  };
}

export function AssistantWorkspace({
  userName,
  userRole,
  permissions,
  status,
  sampleEmails,
  policyDocs,
}: Props) {
  const permSet = new Set(permissions);
  const canCreatePr = permSet.has("pr:create");

  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<AssistantMessageOut[]>([]);
  const [draftsById, setDraftsById] = useState<Record<string, PurchaseRequestDraftOut>>({});
  const [input, setInput] = useState("");
  const [selectedEmailId, setSelectedEmailId] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [confirmingId, setConfirmingId] = useState<string | null>(null);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [error, setError] = useState<CommandError | null>(null);

  const busyRef = useRef(false);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!sending) return;
    const id = window.setInterval(() => setElapsedSec((s) => s + 1), 1000);
    return () => window.clearInterval(id);
  }, [sending]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  async function ensureConversation(): Promise<string | null> {
    if (conversationId) return conversationId;
    const res = await apiPost("/api/assistant/conversations", {});
    if (res.status === 401) {
      window.location.replace("/login");
      return null;
    }
    if (!res.ok) {
      setError(await parseError(res));
      return null;
    }
    const conv = (await res.json()) as ConversationOut;
    setConversationId(conv.conversation_id);
    return conv.conversation_id;
  }

  function startNewConversation() {
    if (busyRef.current) return;
    setConversationId(null);
    setMessages([]);
    setDraftsById({});
    setSelectedEmailId(null);
    setError(null);
  }

  async function sendPrompt(textOverride?: string, emailIdOverride?: string | null) {
    if (busyRef.current) return;
    const msgText = (textOverride ?? input).trim();
    const emailId = emailIdOverride !== undefined ? emailIdOverride : selectedEmailId;
    if (!msgText) return;

    busyRef.current = true;
    setElapsedSec(0);
    setSending(true);
    setError(null);

    try {
      const convId = await ensureConversation();
      if (!convId) return;

      const optimisticUser: AssistantMessageOut = {
        message_id: `local-${crypto.randomUUID()}`,
        role: "user",
        content: emailId ? `[Sample email ${emailId}]\n${msgText}` : msgText,
        created_at: new Date().toISOString(),
        capability_groups: [],
        execution_events: [],
        tool_results: [],
        record_refs: [],
        policy_refs: [],
        draft: null,
        clarification_needed: false,
        permission_denied: false,
        grounding_corrected: false,
        model_used: null,
        latency_ms: null,
      };
      setMessages((prev) => [...prev, optimisticUser]);
      if (textOverride === undefined) setInput("");
      setSelectedEmailId(null);

      const body: { message: string; sample_email_id?: string } = { message: msgText };
      if (emailId) body.sample_email_id = emailId;

      const res = await apiPost(`/api/assistant/conversations/${convId}/messages`, body);
      if (res.status === 401) {
        window.location.replace("/login");
        return;
      }
      if (!res.ok) {
        setError(await parseError(res));
        return;
      }
      const reply = (await res.json()) as AssistantMessageOut;
      if (reply.draft) {
        const d = reply.draft;
        setDraftsById((prev) => ({ ...prev, [d.draft_id]: d }));
      }
      setMessages((prev) => [...prev, reply]);
    } catch {
      setError({
        status: 0,
        code: "NETWORK",
        message: "The server could not be reached. ERP portal pages remain accessible.",
      });
    } finally {
      busyRef.current = false;
      setSending(false);
    }
  }

  async function handleDraftAction(draftId: string, action: "confirm" | "cancel") {
    if (busyRef.current || !conversationId) return;
    busyRef.current = true;
    setConfirmingId(draftId);
    setError(null);
    try {
      const res = await apiPost(
        `/api/assistant/conversations/${conversationId}/${action}`,
        { draft_id: draftId },
      );
      if (res.status === 401) {
        window.location.replace("/login");
        return;
      }
      if (!res.ok) {
        const err = await parseError(res);
        setError(err);
        // If stale confirmation returned a replacement draft, display it for fresh review.
        const replacement = err.details?.replacement_draft as PurchaseRequestDraftOut | undefined;
        if (replacement && replacement.draft_id) {
          setDraftsById((prev) => ({
            ...prev,
            [draftId]: { ...prev[draftId], status: "stale", can_confirm: false },
            [replacement.draft_id]: replacement,
          }));
          setMessages((prev) => [
            ...prev,
            {
              message_id: `stale-${crypto.randomUUID()}`,
              role: "assistant",
              content:
                "Underlying pricing, vendor status, or approval routing changed after preview. " +
                "The previous draft was rejected. Review the updated server-calculated draft below and confirm again if you still wish to submit.",
              created_at: new Date().toISOString(),
              capability_groups: ["procurement"],
              execution_events: [],
              tool_results: [],
              record_refs: [],
              policy_refs: [],
              draft: replacement,
              clarification_needed: false,
              permission_denied: false,
              grounding_corrected: false,
              model_used: null,
              latency_ms: null,
            },
          ]);
        } else if (
          err.code === "DRAFT_EXPIRED" ||
          err.code === "CONVERSATION_STATE_LOST"
        ) {
          setDraftsById((prev) =>
            prev[draftId]
              ? { ...prev, [draftId]: { ...prev[draftId], status: "expired", can_confirm: false } }
              : prev,
          );
        } else if (err.code === "DRAFT_CANCELLED") {
          setDraftsById((prev) =>
            prev[draftId]
              ? { ...prev, [draftId]: { ...prev[draftId], status: "cancelled", can_confirm: false } }
              : prev,
          );
        } else if (
          err.code === "DRAFT_STALE" ||
          err.code === "VENDOR_INACTIVE" ||
          err.code === "DUPLICATE_SUSPECTED"
        ) {
          setDraftsById((prev) =>
            prev[draftId]
              ? { ...prev, [draftId]: { ...prev[draftId], status: "stale", can_confirm: false } }
              : prev,
          );
        }
        return;
      }
      const outcome = (await res.json()) as DraftActionResult;
      setDraftsById((prev) => ({ ...prev, [outcome.draft.draft_id]: outcome.draft }));
      setMessages((prev) => [...prev, outcome.assistant_message]);
    } catch {
      setError({
        status: 0,
        code: "NETWORK",
        message: "Could not confirm the outcome with the server. Check Purchase Requests before retrying.",
      });
    } finally {
      busyRef.current = false;
      setConfirmingId(null);
    }
  }

  const visibleSuggestions = SUGGESTIONS.filter(
    (s) => !s.permission || permSet.has(s.permission),
  );

  return (
    <div className="grid gap-5 lg:grid-cols-[19rem_1fr]">
      {/* Left utility rail */}
      <aside className="space-y-4">
        <section className="rounded-lg border border-border bg-surface p-4 text-xs">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold">Runtime &amp; Governance</h2>
            <span
              data-testid="ollama-status-badge"
              className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                status.ollama_reachable && status.model_installed
                  ? "bg-green-50 text-green-800 ring-1 ring-green-200"
                  : "bg-red-50 text-red-800 ring-1 ring-red-200"
              }`}
            >
              {status.ollama_reachable && status.model_installed ? "Ollama Ready" : "Ollama Offline"}
            </span>
          </div>
          <p className="mt-1.5 text-muted">
            Model: <strong className="font-mono text-foreground">{status.model}</strong> (local CPU inference)
          </p>
          <p className="mt-1 text-muted">
            Session: <strong>{userName}</strong> ({userRole})
          </p>
          <div className="mt-2 flex flex-wrap gap-1">
            {status.available_capabilities.map((c) => (
              <CapabilityBadge key={c} group={c} />
            ))}
          </div>
          <p className="mt-2 border-t border-border pt-2 text-[11px] text-muted">
            AI interprets and proposes; deterministic ERP services validate and execute; authorised humans approve.
          </p>
          <p className="mt-1.5 text-[11px] text-muted">{status.persistence_notice}</p>
          <div className="mt-3">
            <Button
              data-testid="new-conversation-btn"
              tone="secondary"
              disabled={sending || Boolean(confirmingId)}
              onClick={startNewConversation}
            >
              New conversation
            </Button>
          </div>
        </section>

        <section className="rounded-lg border border-border bg-surface p-4 text-xs">
          <h2 className="text-sm font-semibold">Suggested questions</h2>
          <p className="mt-0.5 text-[11px] text-muted">
            Role-aware examples across BI, Procurement, and Operations.
          </p>
          <div className="mt-2.5 flex flex-col gap-1.5">
            {visibleSuggestions.map((s) => (
              <button
                key={s.label}
                type="button"
                disabled={sending || Boolean(confirmingId)}
                onClick={() => void sendPrompt(s.prompt, null)}
                className="rounded-md border border-border bg-background px-2.5 py-1.5 text-left transition-colors hover:border-brand hover:bg-surface disabled:opacity-50"
              >
                <span className="font-semibold text-brand">{s.group}:</span>{" "}
                <span className="text-foreground">{s.label}</span>
              </button>
            ))}
          </div>
        </section>

        {canCreatePr && sampleEmails ? (
          <section
            data-testid="sample-mailbox-panel"
            className="rounded-lg border border-border bg-surface p-4 text-xs"
          >
            <h2 className="text-sm font-semibold">Sample mailbox</h2>
            <p className="mt-0.5 font-medium text-blue-900">{sampleEmails.source_label}</p>
            <p className="mt-0.5 text-[11px] text-muted">{sampleEmails.disclosure}</p>
            <div className="mt-2.5 space-y-2">
              {sampleEmails.emails.map((mail) => (
                <div
                  key={mail.message_id}
                  className={`rounded-md border p-2 ${
                    selectedEmailId === mail.message_id
                      ? "border-brand bg-blue-50/40"
                      : "border-border bg-background"
                  }`}
                >
                  <p className="font-mono text-[10px] text-muted">{mail.message_id}</p>
                  <p className="font-medium text-foreground">{mail.subject}</p>
                  <p className="text-[11px] text-muted">From: {mail.from_address}</p>
                  <div className="mt-1.5 flex gap-2">
                    <button
                      type="button"
                      data-testid={`process-email-${mail.message_id}`}
                      disabled={sending || Boolean(confirmingId)}
                      onClick={() =>
                        void sendPrompt(
                          `Extract the purchase request from sample email ${mail.message_id} and prepare a validated draft if all details are valid.`,
                          mail.message_id,
                        )
                      }
                      className="rounded bg-brand px-2 py-1 text-[11px] font-semibold text-white hover:bg-brand-strong disabled:opacity-50"
                    >
                      Extract &amp; draft
                    </button>
                    <button
                      type="button"
                      disabled={sending || Boolean(confirmingId)}
                      onClick={() => setSelectedEmailId(mail.message_id)}
                      className="rounded border border-border bg-surface px-2 py-1 text-[11px] font-medium hover:bg-background disabled:opacity-50"
                    >
                      Attach
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </section>
        ) : null}

        {policyDocs ? (
          <section
            data-testid="policy-library-panel"
            className="rounded-lg border border-border bg-surface p-4 text-xs"
          >
            <h2 className="text-sm font-semibold">Policy library</h2>
            <p className="mt-0.5 font-medium text-blue-900">{policyDocs.source_label}</p>
            <ul className="mt-2 space-y-1.5">
              {policyDocs.documents.map((doc) => (
                <li key={doc.doc_id} className="rounded border border-border bg-background px-2 py-1.5">
                  <p className="font-medium text-foreground">{doc.doc_id} · {doc.title}</p>
                  <p className="text-[10px] text-muted">{doc.classification} · {doc.record_source}</p>
                </li>
              ))}
            </ul>
          </section>
        ) : null}
      </aside>

      {/* Main chat workspace */}
      <section className="flex min-h-[38rem] flex-col rounded-lg border border-border bg-surface">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
          <div>
            <h2 className="text-sm font-semibold">Conversational Workspace</h2>
            <p className="text-xs text-muted">
              {conversationId
                ? `Active conversation: ${conversationId}`
                : "Start a conversation by typing a business question or selecting a sample email."}
            </p>
          </div>
          <span className="rounded bg-background px-2 py-0.5 text-[11px] text-muted">
            {status.available_tools.length} role-permitted read/preview tools · 0 approval tools
          </span>
        </div>

        <div
          data-testid="assistant-messages"
          className="flex-1 space-y-4 overflow-y-auto p-4"
        >
          {messages.length === 0 ? (
            <div className="rounded-lg border border-dashed border-border bg-background/50 p-6 text-center text-sm text-muted">
              <p className="font-medium text-foreground">Poly Packaging Governed AI Assistant</p>
              <p className="mt-1 text-xs">
                Ask about inventory, low-stock materials, pending purchase orders, monthly order intake,
                delayed sales orders, production status, company policies, or prepare a purchase request draft
                from chat or the local sample mailbox.
              </p>
              <p className="mt-2 text-xs">
                No financial approvals, purchase order creations, goods receipts, or stock changes can be executed by the AI.
              </p>
            </div>
          ) : null}

          {messages.map((m) => {
            const latestDraft = m.draft ? draftsById[m.draft.draft_id] ?? m.draft : null;
            return (
              <article
                key={m.message_id}
                data-testid={`msg-${m.role}`}
                className={`space-y-2.5 rounded-lg border p-3.5 ${
                  m.role === "user"
                    ? "ml-8 border-brand/30 bg-blue-50/40"
                    : "mr-4 border-border bg-background/40"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-semibold text-foreground">
                      {m.role === "user" ? userName : "AI Assistant"}
                    </span>
                    {m.capability_groups?.map((g) => (
                      <CapabilityBadge key={g} group={g} />
                    ))}
                    {m.permission_denied ? (
                      <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
                        Access Restricted
                      </span>
                    ) : null}
                    {m.grounding_corrected ? (
                      <span className="rounded bg-blue-100 px-1.5 py-0.5 text-[10px] font-semibold text-blue-900">
                        Deterministic Grounding Applied
                      </span>
                    ) : null}
                  </div>
                  {m.latency_ms !== null && m.latency_ms !== undefined ? (
                    <span className="font-mono text-[10px] text-muted">
                      {m.model_used ? `${m.model_used} · ` : ""}
                      {(m.latency_ms / 1000).toFixed(1)}s
                    </span>
                  ) : null}
                </div>

                {m.execution_events && m.execution_events.length > 0 ? (
                  <ExecutionTimeline events={m.execution_events} />
                ) : null}

                <div
                  data-testid={`msg-content-${m.role}`}
                  className="whitespace-pre-line text-sm leading-relaxed text-foreground"
                >
                  {m.content}
                </div>

                {m.tool_results && m.tool_results.length > 0 ? (
                  <div className="space-y-2">
                    {m.tool_results.map((block, idx) => (
                      <ToolResultCard key={`${m.message_id}-tool-${idx}`} block={block} />
                    ))}
                  </div>
                ) : null}

                {m.policy_refs && m.policy_refs.length > 0 ? (
                  <PolicyRefList refs={m.policy_refs} />
                ) : null}

                {m.record_refs && m.record_refs.length > 0 ? (
                  <RecordRefChips refs={m.record_refs} />
                ) : null}

                {latestDraft ? (
                  <DraftConfirmationCard
                    draft={latestDraft}
                    pending={confirmingId === latestDraft.draft_id}
                    onConfirm={(id) => void handleDraftAction(id, "confirm")}
                    onCancel={(id) => void handleDraftAction(id, "cancel")}
                  />
                ) : null}
              </article>
            );
          })}

          {sending ? (
            <div
              role="status"
              data-testid="assistant-loading"
              className="flex items-center gap-3 rounded-lg border border-blue-200 bg-blue-50 px-4 py-3 text-xs text-blue-950"
            >
              <span className="inline-block h-3 w-3 animate-ping rounded-full bg-brand" />
              <span>
                Interpreting request with local model <strong className="font-mono">{status.model}</strong> and querying deterministic ERP services… ({elapsedSec}s)
              </span>
            </div>
          ) : null}

          <div ref={bottomRef} />
        </div>

        <div className="border-t border-border p-4">
          <ErrorBox error={error} />
          {selectedEmailId ? (
            <div className="mb-2 flex items-center justify-between rounded-md border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs text-blue-950">
              <span>Attached sample email: <strong className="font-mono">{selectedEmailId}</strong></span>
              <button
                type="button"
                onClick={() => setSelectedEmailId(null)}
                className="font-semibold underline"
              >
                Remove
              </button>
            </div>
          ) : null}
          <form
            className="flex flex-col gap-2 sm:flex-row"
            onSubmit={(e) => {
              e.preventDefault();
              void sendPrompt();
            }}
          >
            <textarea
              data-testid="assistant-input"
              rows={2}
              maxLength={4000}
              disabled={sending || Boolean(confirmingId)}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void sendPrompt();
                }
              }}
              placeholder="Ask a business question, search a company policy, or paste a procurement request…"
              className="flex-1 rounded-md border border-border bg-white px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand/20 disabled:bg-background"
            />
            <div className="flex items-end">
              <Button
                type="submit"
                data-testid="assistant-send-btn"
                disabled={sending || Boolean(confirmingId) || !input.trim()}
              >
                {sending ? "Sending…" : "Send"}
              </Button>
            </div>
          </form>
        </div>
      </section>
    </div>
  );
}
