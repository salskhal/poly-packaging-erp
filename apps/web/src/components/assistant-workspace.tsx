"use client";

import { useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  BookOpen,
  Bot,
  ChevronDown,
  Cpu,
  Mail,
  PanelRightClose,
  PanelRightOpen,
  Paperclip,
  Plus,
  ShieldCheck,
  Sparkles,
  User,
  X,
} from "lucide-react";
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
import { cn } from "@/lib/utils";
import {
  CapabilityBadge,
  DraftConfirmationCard,
  ExecutionTimeline,
  PolicyRefList,
  RecordRefChips,
  ToolResultCard,
} from "./assistant-cards";
import { ErrorBox, type CommandError } from "./command";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card } from "./ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "./ui/collapsible";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "./ui/dropdown-menu";
import { ScrollArea } from "./ui/scroll-area";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "./ui/sheet";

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
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [mobileInspectorOpen, setMobileInspectorOpen] = useState(false);
  const [govOpen, setGovOpen] = useState(false);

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
    setMobileInspectorOpen(false);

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
        } else if (err.code === "DRAFT_EXPIRED" || err.code === "CONVERSATION_STATE_LOST") {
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
          err.code === "CONFIRMED_TERMS_CHANGED" ||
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
  // Pick a balanced mix across BI, Procurement, and Operations for the 6 starter cards.
  const starterSuggestions = [
    ...visibleSuggestions.filter((s) => s.group === "BI").slice(0, 2),
    ...visibleSuggestions.filter((s) => s.group === "Procurement").slice(0, 2),
    ...visibleSuggestions.filter((s) => s.group === "Operations").slice(0, 2),
  ].slice(0, 6);
  const ollamaReady = status.ollama_reachable && status.model_installed;

  function renderInspectorContent() {
    return (
      <div className="space-y-4 p-4 text-xs">
        {/* Runtime & Governance collapsible card */}
        <Collapsible open={govOpen} onOpenChange={setGovOpen}>
          <Card className="overflow-hidden shadow-none">
            <CollapsibleTrigger className="flex w-full cursor-pointer items-center justify-between gap-2 px-3.5 py-2.5 text-left hover:bg-muted-bg/50">
              <span className="inline-flex items-center gap-1.5 font-semibold text-foreground">
                <Cpu className="size-3.5 text-brand" />
                Runtime &amp; Governance
              </span>
              <ChevronDown
                className={cn(
                  "size-3.5 text-muted-foreground transition-transform duration-150",
                  govOpen ? "rotate-180" : "rotate-0",
                )}
              />
            </CollapsibleTrigger>
            <CollapsibleContent className="space-y-2 border-t border-border px-3.5 py-3">
              <p className="text-muted-foreground">
                Model: <strong className="font-mono text-foreground">{status.model}</strong> (local CPU)
              </p>
              <p className="text-muted-foreground">
                Session: <strong className="text-foreground">{userName}</strong> ({userRole})
              </p>
              <div className="flex flex-wrap gap-1 pt-0.5">
                {status.available_capabilities.map((c) => (
                  <CapabilityBadge key={c} group={c} />
                ))}
              </div>
              <p className="border-t border-border/70 pt-2 text-[11px] leading-relaxed text-muted-foreground">
                AI interprets and proposes; deterministic ERP services validate and execute;
                authorised humans approve.
              </p>
              <p className="text-[11px] leading-relaxed text-muted-foreground">
                {status.persistence_notice}
              </p>
            </CollapsibleContent>
          </Card>
        </Collapsible>

        {/* Sample Mailbox Panel (Procurement / pr:create only) */}
        {canCreatePr && sampleEmails ? (
          <Card data-testid="sample-mailbox-panel" className="p-3.5 shadow-none">
            <div className="flex items-center gap-1.5">
              <Mail className="size-3.5 text-brand" />
              <h2 className="text-xs font-semibold text-foreground">Sample mailbox</h2>
            </div>
            <p className="mt-1 font-medium text-brand-strong">{sampleEmails.source_label}</p>
            <p className="mt-0.5 text-[11px] leading-snug text-muted-foreground">
              {sampleEmails.disclosure}
            </p>
            <div className="mt-2.5 space-y-2">
              {sampleEmails.emails.map((mail) => (
                <div
                  key={mail.message_id}
                  className={cn(
                    "rounded-lg border p-2.5 transition-colors",
                    selectedEmailId === mail.message_id
                      ? "border-brand bg-accent/60"
                      : "border-border bg-muted-bg/35 hover:bg-muted-bg/60",
                  )}
                >
                  <p className="font-mono text-[10px] text-muted-foreground">{mail.message_id}</p>
                  <p className="mt-0.5 font-medium text-foreground leading-snug">{mail.subject}</p>
                  <p className="mt-0.5 truncate text-[11px] text-muted-foreground">
                    From: {mail.from_address}
                  </p>
                  <div className="mt-2 flex gap-1.5">
                    <Button
                      type="button"
                      size="xs"
                      data-testid={`process-email-${mail.message_id}`}
                      disabled={sending || Boolean(confirmingId)}
                      onClick={() =>
                        void sendPrompt(
                          `Extract the purchase request from sample email ${mail.message_id} and prepare a validated purchase request draft. A draft is non-binding; I will review and confirm it myself.`,
                          mail.message_id,
                        )
                      }
                    >
                      Extract &amp; draft
                    </Button>
                    <Button
                      type="button"
                      size="xs"
                      variant="outline"
                      disabled={sending || Boolean(confirmingId)}
                      onClick={() => {
                        setSelectedEmailId(mail.message_id);
                        setMobileInspectorOpen(false);
                      }}
                    >
                      Attach
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          </Card>
        ) : null}

        {/* Policy Library Panel */}
        {policyDocs ? (
          <Card data-testid="policy-library-panel" className="p-3.5 shadow-none">
            <div className="flex items-center gap-1.5">
              <BookOpen className="size-3.5 text-brand" />
              <h2 className="text-xs font-semibold text-foreground">Policy library</h2>
            </div>
            <p className="mt-1 font-medium text-brand-strong">{policyDocs.source_label}</p>
            <ul className="mt-2 space-y-1.5">
              {policyDocs.documents.map((doc) => (
                <li
                  key={doc.doc_id}
                  className="rounded-lg border border-border/80 bg-muted-bg/35 px-2.5 py-2"
                >
                  <p className="font-medium text-foreground leading-snug">
                    {doc.doc_id} · {doc.title}
                  </p>
                  <p className="mt-0.5 text-[10px] text-muted-foreground">
                    {doc.classification} · {doc.record_source}
                  </p>
                </li>
              ))}
            </ul>
          </Card>
        ) : null}
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-1 overflow-hidden bg-background">
      {/* Main Chat Column: Fixed Header + Independent Scrollable Stream + Pinned Bottom Chat Bar */}
      <section className="flex min-w-0 flex-1 flex-col bg-surface">
        {/* Pinned Chat Sub-Header */}
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border bg-surface px-4 py-2.5 md:px-6">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-accent text-brand">
              <Bot className="size-4" />
            </span>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-sm font-semibold tracking-tight text-foreground">
                  Conversational Workspace
                </h1>
                <Badge
                  data-testid="ollama-status-badge"
                  variant={ollamaReady ? "success" : "destructive"}
                  className="text-[10px] font-semibold uppercase"
                >
                  {ollamaReady ? "Ollama Ready" : "Ollama Offline"}
                </Badge>
              </div>
              <p className="truncate text-[11px] text-muted-foreground">
                {conversationId
                  ? `Session ${conversationId} · ${status.model}`
                  : `${status.available_tools.length} role-permitted read/preview tools · 0 approval tools · ${status.model}`}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              data-testid="new-conversation-btn"
              disabled={sending || Boolean(confirmingId)}
              onClick={startNewConversation}
            >
              <Plus className="size-3.5" />
              New chat
            </Button>

            {/* Desktop inspector toggle */}
            <Button
              type="button"
              variant="ghost"
              size="icon"
              data-testid="inspector-toggle"
              className="hidden lg:inline-flex text-muted-foreground hover:text-foreground"
              onClick={() => setInspectorOpen((v) => !v)}
              aria-label={inspectorOpen ? "Hide context panel" : "Show context panel"}
              title={inspectorOpen ? "Hide Mailbox & Policies panel" : "Show Mailbox & Policies panel"}
            >
              {inspectorOpen ? (
                <PanelRightClose className="size-4" />
              ) : (
                <PanelRightOpen className="size-4" />
              )}
            </Button>

            {/* Mobile/tablet inspector sheet button */}
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="lg:hidden"
              onClick={() => setMobileInspectorOpen(true)}
            >
              <PanelRightOpen className="size-3.5" />
              Context
            </Button>
          </div>
        </div>

        {/* Independent Scrollable Message Stream */}
        <div
          data-testid="assistant-messages"
          className="min-h-0 flex-1 overflow-y-auto px-4 py-5 md:px-6"
        >
          <div className="mx-auto max-w-3xl space-y-5">
            {messages.length === 0 ? (
              <div className="py-6">
                <div className="mx-auto max-w-xl text-center">
                  <span className="mx-auto flex size-12 items-center justify-center rounded-2xl bg-accent text-brand shadow-xs">
                    <Sparkles className="size-6" />
                  </span>
                  <h2 className="mt-3 text-lg font-semibold tracking-tight text-foreground">
                    Poly Packaging Governed AI Assistant
                  </h2>
                  <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                    Ask about inventory, low-stock materials, pending purchase orders, monthly order
                    intake, delayed sales orders, production status, company policies, or draft a
                    purchase request from chat or the local sample mailbox.
                  </p>
                  <div className="mt-3 flex flex-wrap items-center justify-center gap-1.5">
                    {status.available_capabilities.map((c) => (
                      <CapabilityBadge key={c} group={c} />
                    ))}
                  </div>
                </div>

                {/* Role-aware starter prompt cards */}
                <div className="mt-6 grid gap-2 sm:grid-cols-2">
                  {starterSuggestions.map((s) => (
                    <button
                      key={s.label}
                      type="button"
                      disabled={sending || Boolean(confirmingId)}
                      onClick={() => void sendPrompt(s.prompt, null)}
                      className="group cursor-pointer rounded-xl border border-border bg-background/60 p-3 text-left transition-all hover:border-brand/50 hover:bg-accent/35 disabled:opacity-50"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[11px] font-semibold uppercase tracking-wider text-brand">
                          {s.group}
                        </span>
                        <ArrowUp className="size-3.5 rotate-45 text-muted-foreground/50 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-brand" />
                      </div>
                      <p className="mt-1 text-xs font-medium text-foreground">{s.label}</p>
                      <p className="mt-0.5 line-clamp-1 text-[11px] text-muted-foreground">
                        {s.prompt}
                      </p>
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            {messages.map((m) => {
              const latestDraft = m.draft ? draftsById[m.draft.draft_id] ?? m.draft : null;
              const isUser = m.role === "user";
              return (
                <article
                  key={m.message_id}
                  data-testid={`msg-${m.role}`}
                  className={cn(
                    "flex gap-3",
                    isUser ? "justify-end" : "justify-start",
                  )}
                >
                  {!isUser ? (
                    <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full bg-brand text-white shadow-xs">
                      <Bot className="size-3.5" />
                    </span>
                  ) : null}

                  <div
                    className={cn(
                      "min-w-0 space-y-2.5 rounded-2xl border px-4 py-3",
                      isUser
                        ? "max-w-[85%] border-brand/25 bg-accent/70 text-foreground"
                        : "w-full border-border bg-background/40 text-foreground",
                    )}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-semibold text-foreground">
                          {isUser ? userName : "AI Assistant"}
                        </span>
                        {m.capability_groups?.map((g) => (
                          <CapabilityBadge key={g} group={g} />
                        ))}
                        {m.permission_denied ? (
                          <Badge variant="warning" className="text-[10px]">
                            Access Restricted
                          </Badge>
                        ) : null}
                        {m.grounding_corrected ? (
                          <Badge variant="info" className="text-[10px]">
                            Deterministic Grounding
                          </Badge>
                        ) : null}
                      </div>
                      {m.latency_ms !== null && m.latency_ms !== undefined ? (
                        <span className="font-mono text-[10px] text-muted-foreground">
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
                  </div>

                  {isUser ? (
                    <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full bg-secondary text-secondary-foreground">
                      <User className="size-3.5" />
                    </span>
                  ) : null}
                </article>
              );
            })}

            {sending ? (
              <div
                role="status"
                data-testid="assistant-loading"
                className="flex items-center gap-3 rounded-xl border border-blue-200 bg-blue-50/80 px-4 py-3 text-xs text-blue-950"
              >
                <span className="inline-block size-2.5 animate-ping rounded-full bg-brand" />
                <span>
                  Interpreting request with local model{" "}
                  <strong className="font-mono">{status.model}</strong> and querying deterministic
                  ERP services… ({elapsedSec}s)
                </span>
              </div>
            ) : null}

            <div ref={bottomRef} />
          </div>
        </div>

        {/* Permanently Pinned Bottom Chat Composer Bar */}
        <div className="shrink-0 border-t border-border bg-surface/95 px-4 py-3 backdrop-blur md:px-6">
          <div className="mx-auto max-w-3xl space-y-2">
            <ErrorBox error={error} />

            <form
              onSubmit={(e) => {
                e.preventDefault();
                void sendPrompt();
              }}
              className="rounded-2xl border border-input bg-background/50 p-2 shadow-xs transition-all focus-within:border-brand/60 focus-within:bg-surface focus-within:ring-2 focus-within:ring-brand/15"
            >
              {selectedEmailId ? (
                <div className="mb-1.5 flex items-center justify-between gap-2 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs text-blue-950">
                  <span className="inline-flex items-center gap-1.5">
                    <Paperclip className="size-3.5" />
                    Attached sample email: <strong className="font-mono">{selectedEmailId}</strong>
                  </span>
                  <button
                    type="button"
                    onClick={() => setSelectedEmailId(null)}
                    className="rounded p-0.5 hover:bg-blue-100"
                    aria-label="Remove attached sample email"
                  >
                    <X className="size-3.5" />
                  </button>
                </div>
              ) : null}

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
                placeholder="Ask about inventory, low stock, orders, policies, or draft a purchase request… (Enter to send)"
                className="w-full resize-none bg-transparent px-2 py-1 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none disabled:opacity-60"
              />

              <div className="mt-1 flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-1.5 px-1">
                <div className="flex items-center gap-2">
                  {canCreatePr && sampleEmails && sampleEmails.emails.length > 0 ? (
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button
                          type="button"
                          variant="ghost"
                          size="xs"
                          disabled={sending || Boolean(confirmingId)}
                          className="text-muted-foreground hover:text-foreground"
                        >
                          <Paperclip className="size-3.5" />
                          Attach email
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="start" className="w-72">
                        <DropdownMenuLabel>
                          Local sample mailbox (Outlook simulation)
                        </DropdownMenuLabel>
                        <DropdownMenuSeparator />
                        {sampleEmails.emails.map((mail) => (
                          <DropdownMenuItem
                            key={mail.message_id}
                            onSelect={() => setSelectedEmailId(mail.message_id)}
                          >
                            <Mail className="size-3.5 shrink-0 text-brand" />
                            <div className="min-w-0">
                              <p className="font-mono text-[10px] text-muted-foreground">
                                {mail.message_id}
                              </p>
                              <p className="truncate font-medium">{mail.subject}</p>
                            </div>
                          </DropdownMenuItem>
                        ))}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  ) : null}

                  <span className="hidden items-center gap-1 text-[11px] text-muted-foreground sm:inline-flex">
                    <ShieldCheck className="size-3.5 text-emerald-700" />
                    Read/preview only · Human confirmation required for PRs
                  </span>
                </div>

                <Button
                  type="submit"
                  size="sm"
                  data-testid="assistant-send-btn"
                  disabled={sending || Boolean(confirmingId) || !input.trim()}
                >
                  {sending ? (
                    "Thinking…"
                  ) : (
                    <>
                      <span>Send</span>
                      <ArrowUp className="size-3.5" />
                    </>
                  )}
                </Button>
              </div>
            </form>
          </div>
        </div>
      </section>

      {/* Collapsible Right-Hand Context Panel (Desktop >= lg) */}
      {inspectorOpen ? (
        <aside
          data-testid="assistant-inspector"
          className="hidden h-full w-80 shrink-0 flex-col border-l border-border bg-background/70 lg:flex"
        >
          <div className="flex h-12 shrink-0 items-center justify-between border-b border-border bg-surface/80 px-4">
            <span className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              Context &amp; Sources
            </span>
            <Badge variant="muted" className="text-[10px]">
              Simulated M365
            </Badge>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto">{renderInspectorContent()}</div>
        </aside>
      ) : null}

      {/* Mobile / Tablet Context Sheet */}
      <Sheet open={mobileInspectorOpen} onOpenChange={setMobileInspectorOpen}>
        <SheetContent side="right" className="w-80 p-0">
          <SheetHeader>
            <SheetTitle>Context &amp; Sources</SheetTitle>
          </SheetHeader>
          <ScrollArea className="min-h-0 flex-1">{renderInspectorContent()}</ScrollArea>
        </SheetContent>
      </Sheet>
    </div>
  );
}
