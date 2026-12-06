# Milestone 4 — Implementation Report (Agentic AI Assistant)

**Date:** 2026-12-05  
**Baseline:** M3 checkpoint `f90b315` (original baseline `82cec42`)  
**Governing principle:** *AI interprets and proposes. Deterministic services validate and execute. Authorised humans approve.*

---

## 1. Executive Summary

Milestone 4 implements a governed conversational AI assistant integrated into the existing FastAPI + PostgreSQL + Next.js ERP application using **LangGraph** (`langgraph==1.2.25`), **`langchain-ollama==1.2.0`**, and the installed local **`qwen3:8b`** model running on Ollama (`127.0.0.1:11434`, zero-cost local CPU inference).

- **Architecture:** One conversational assistant, one primary LangGraph `agent` node, three logical capability groups (**Business Intelligence**, **Procurement**, **Operations**), 18 typed role-filtered read/preview tools, a controlled tool executor, a LangGraph `interrupt()` human confirmation pause for proposed purchase requests, a purely deterministic `submit_draft` node, a post-response `grounding_guard` node, and `InMemorySaver` checkpointing.
- **Security boundary:** Every assistant request originates from an authenticated session cookie. Identity and permissions are derived server-side via `access.agent_context(ctx)` (`actor_type="agent_tool"`, human-only permissions stripped). No approval, PO creation, goods receipt, hold release, SQL, shell, filesystem, HTTP, or admin tools exist in the registry.
- **Honest integration labelling:** Outlook is implemented as **Local sample mailbox — Outlook simulation.** (`seed/sample_emails/`). SharePoint is implemented as **Local policy library — SharePoint simulation.** (PostgreSQL full-text search over `seed/documents/`). Email and Teams notifications remain simulated outbox rows. Dynamics 365, Dataverse, Microsoft Graph, and Entra ID remain architecture-only.

---

## 2. Backend Implementation Map

| Module | Responsibility |
|---|---|
| `services/api/app/core/config.py` | Bounded assistant configuration: `ollama_timeout_seconds=120`, `ollama_keep_alive="30m"`, `ollama_num_ctx=4096`, `ollama_num_predict=384`, `assistant_max_graph_steps=12`, `assistant_max_tool_calls=6`, `assistant_draft_ttl_minutes=15`, `assistant_max_history_messages=16`. |
| `services/api/app/integrations/mailbox.py` | **Local sample mailbox — Outlook simulation.** Allowlisted `seed/sample_emails/` directory, strict ID regex `^[A-Za-z0-9_-]{1,64}$`, `resolved.is_relative_to(root)` path-traversal and symlink guard. |
| `services/api/app/services/documents.py` | **Local policy library — SharePoint simulation.** PostgreSQL full-text search (`websearch_to_tsquery` + `ts_rank_cd` + OR-lexeme and ILIKE fallbacks) over `documents`/`document_chunks`; enforces `docs:read` and `FINANCE_RESTRICTED` → `finance:read`. |
| `services/api/app/schemas/assistant.py` | Strict Pydantic v2 request/response contracts (exported to `apps/web/src/lib/api-types.gen.ts`). |
| `services/api/app/agents/extraction.py` | Dedicated schema-constrained Ollama JSON extractor (`OLLAMA_EXTRACTION_SCHEMA` with explicit `required` array, no tools bound, 1 bounded schema retry), delimiter-breakout sanitization (`sanitize_untrusted_text`), secondary regex injection detector, and deterministic `purchasing.resolve` candidate matching. |
| `services/api/app/agents/drafts.py` | `PendingDraft` (bound to `user_id`, `employee_id`, `conversation_id`, `draft_id`, TTL, canonical `PurchaseRequestInput`, SHA-256 `fingerprint`, `idempotency_key=draft-{draft_id}`), bounded `AssistantStore` (`MAX_CONVERSATIONS_GLOBAL=200`, `MAX_CONVERSATIONS_PER_USER=20`, `MAX_MESSAGES_PER_CONVERSATION=60`), `InMemorySaver`, `has_pending_interrupt()`, `purge_user()`, and role-downgrade redaction (`visible_messages`). |
| `services/api/app/agents/tools.py` | Explicit 18-tool `TOOL_SPECS` registry (6 BI, 6 Procurement, 6 Operations), `ToolInput` (`extra="forbid"`, NUL rejection, bounded positive `Decimal` quantity), role-filtered schema binding, controlled `execute_tool` (permission re-check, Pydantic validation, duplicate-call loop guard, audit logging, structured error handling). |
| `services/api/app/agents/grounding.py` | Authoritative `deterministic_summary()` formatter and `verify_and_ground_response()` contradiction guard (prohibited-action claims, premature submission claims, fabricated record IDs, M0 G1 `below_reorder` contradictions, RM001 unconfirmed-inbound protection, order-intake-as-revenue guard, availability quantity & AED currency cross-checks). |
| `services/api/app/agents/graph.py` | Real LangGraph `StateGraph` (`agent`, `tools`, `confirm_draft` with `interrupt()`, `submit_draft`, `cancel_draft`, `grounding_guard`) with `ContextVar` isolation so DB sessions and credentials never enter checkpoints. |
| `services/api/app/agents/service.py` | Conversation lifecycle, strict `rec.lock` → `draft.lock` ordering, `_enforce_role_change_hygiene()`, explicit human confirm/cancel handlers, draft freshness & `has_pending_interrupt` checks, and durable PostgreSQL `IdempotencyRecord` post-commit recovery. |
| `services/api/app/api/routes/assistant.py` | Thin FastAPI router under `/api/assistant/*` (`status`, `sample-emails`, `sample-emails/{email_id}`, `documents`, `conversations`, `conversations/{id}`, `conversations/{id}/messages`, `conversations/{id}/confirm`, `conversations/{id}/cancel`), covered by existing CSRF and Origin middleware. |
| `services/api/app/services/procurement.py`, `reports.py`, `audit_view.py`, `auth.py`, `purchasing.py` | Read-only approver/task visibility for `agent_tool` contexts (without granting write authority), non-sensitive agent audit keys in `OPEN_KEYS`, `purge_user` on logout/deactivation, and `on_behalf_of_employee_id` attribution on `purchase_request.created`. |

---

## 3. Frontend Implementation (`/assistant`)

- Enabled **AI Assistant** in `apps/web/src/lib/navigation.ts` and regenerated `apps/web/src/lib/api-types.gen.ts` from FastAPI OpenAPI.
- Built `apps/web/src/app/(app)/assistant/page.tsx` using Next.js 16.5 Cache Components (`<Suspense>` partial prerendering, zero unauthenticated business data).
- Built `apps/web/src/components/assistant-workspace.tsx` and `apps/web/src/components/assistant-cards.tsx`:
  - Live Ollama readiness badge (`qwen3:8b`, local CPU indicator), role-filtered capability badges, persistence notice (`InMemorySaver`), and role-aware suggested prompts.
  - **Sample mailbox** panel (`Local sample mailbox — Outlook simulation.`) hidden from roles lacking `pr:create` (`ADMIN`), with one-click **Extract & draft** and **Attach** actions.
  - **Policy library** panel (`Local policy library — SharePoint simulation.`) displaying authorised policy documents and provenance.
  - Observable **Execution Trace** timeline, **Authoritative ERP Data** structured cards/tables (distinct from LLM prose), clickable source-record links, and **Policy References** cards.
  - **Purchase Request Draft Confirmation Card** clearly stating *Non-binding server-calculated draft — not submitted*, showing server-calculated totals, availability, BR04 vendor status, approval stages, expiry timestamp, and explicit **Confirm & Submit** / **Cancel Draft** controls that sync status on terminal `409` conflicts.
  - Raised `experimental.proxyTimeout` to `180_000` ms in `apps/web/next.config.ts` so local CPU LLM inference never hits Next.js's default 30 s rewrite proxy timeout.

---

## 4. Confirmed-Draft & Human-in-the-Loop Flow

1. User asks via chat or selects a sample email (`SYN-MAIL-001`..`SYN-MAIL-004`).
2. `extract_purchase_request_from_email` (for emails/pasted text) runs a dedicated schema-constrained Ollama JSON call (`format=OLLAMA_EXTRACTION_SCHEMA`, no tools) and resolves candidates via `purchasing.resolve`.
3. `draft_purchase_request` resolves material/vendor server-side (asking for clarification on ambiguity or missing vendor rather than guessing), calls `purchasing.preview` (zero DB write), blocks BR04 inactive vendors and BR06 duplicates cleanly, and stages a `PendingDraft` bound to `(user_id, employee_id, conversation_id, draft_id, TTL, canonical_input, fingerprint)`.
4. LangGraph routes to `confirm_draft` and pauses at `interrupt()`. No purchase request row exists in PostgreSQL. Typing "confirmed" in chat does **not** confirm or submit the draft.
5. Clicking **Confirm & Submit** calls `POST /api/assistant/conversations/{id}/confirm` with CSRF + Origin protection. The server revalidates live session/permissions, draft ownership, TTL, active `interrupt()` checkpoint, and `purchasing.preview` freshness/fingerprint (returning `409 DRAFT_STALE` + updated replacement draft if price/vendor/routing changed).
6. Resuming `Command(resume={"decision": "confirm", "draft_id": ...})` runs the deterministic `submit_draft` node → `purchasing.submit(..., key=f"draft-{draft_id}", channel=draft.source_channel)`. Retries and post-commit response failures recover the exact committed PR idempotently from PostgreSQL `IdempotencyRecord` without creating duplicates.
7. Downstream approvals, purchase order creation, goods receipts, and sales-order hold releases remain strictly human-only in the ERP portal.

---

## 5. Independent Security Validation & Revalidation

An independent read-only validation agent audited all M4 backend, frontend, test, and evaluation code.

- **Initial audit findings:** 0 Critical, 2 High (`HIGH-1` role-downgrade hygiene gaps; `HIGH-2` missing `rec.lock` on confirm/cancel and `has_pending_interrupt` check), 4 Medium (`MEDIUM-1` untrusted metadata delimiting/sanitization; `MEDIUM-2` `"order "` substring bug matching `"reorder"`, unsolicited tool filters, numeric grounding check; `MEDIUM-3` bounded store & logout/deactivation purge; `MEDIUM-4` post-commit recovery audit/message backfill, superseded draft audit, multi-draft guard, stale checkpoint drop), 2 Low (`LOW-1` UI renderers + 409 state sync; `LOW-2` quantity bounds, NUL rejection, route/tool permission parity), 3 Info.
- **Resolution & independent revalidation:** All findings were fixed and covered by 18 new targeted regression tests in `services/api/tests/test_m4_validation.py`. The independent read-only validator re-audited all modified files and confirmed **HIGH-1, HIGH-2, MEDIUM-1, MEDIUM-3, MEDIUM-4, LOW-2, and INFO-1..3 RESOLVED**, plus surfaced 3 minor patch follow-ups (`eval_ollama.py` `"UNITS"`→`"PCS"`/`"ROLL"`, `grounding.py` `approval_steps` typo, and `audit_view.py` `"recovered"` key in `OPEN_KEYS`), all of which were immediately fixed and re-verified.

---

## 6. Verification Summary

- **Automated backend suite (`uv run pytest -q`, isolated `poly_erp_test`):** **651 passed, 0 failed** (585 M1–M3 baseline tests + 48 M4 core tests across `test_m4_tools_and_registry.py`, `test_m4_drafts_and_isolation.py`, `test_m4_security_and_failures.py` + 18 validation regression tests in `test_m4_validation.py`; one `starlette 1.10`/`httpx2` cookie-jar test helper line in `tests/test_hardening.py` was updated to clear cookies before presenting the revoked cookie).
- **Static & schema checks:** `uv run ruff check app scripts` (0 errors), `uv run alembic check` (no drift), `uv run python scripts/export_ts_types.py --check` (up to date), `npm run lint` / `npm run typecheck` / `npm run build` (all passed cleanly).
- **Live Ollama `qwen3:8b` evaluation harness:** See [docs/agent-evaluation.md](agent-evaluation.md).
- **Real-browser verification (`apps/web/scripts/browser-assistant.mjs`):** 12/12 checks passed on headless Chrome CDP against disposable `poly_erp_test` + live Ollama `qwen3:8b` with 0 console/page JS exceptions (including Finance vs Employee TS06 isolation, TS01 low stock, TS07 refusal, sample email `SYN-MAIL-002` → draft card → explicit Confirm → `PR-2026-005` → Manager & Finance approvals → `PO-2026-104` → Goods Receipt → stock `520 → 2,520 KG`).
- **Source integrity:** Assessment file SHA-256 hashes verified unchanged (`verify-source-files.ps1`); primary seeded database `poly_erp` verified untouched (4 PRs, 3 POs, 0 goods receipts, 10 balances, 4 documents).

---

## 7. Known Prototype Limitations & M5 Carry-Forward

1. **Volatile checkpointer (`R23`):** `InMemorySaver` and `AssistantStore` are in-process memory (bounded, single-worker). Pending confirmations do not survive API restarts (`409 CONVERSATION_STATE_LOST`), while committed PRs are durable in PostgreSQL. Production upgrade: `PostgresSaver`.
2. **Local CPU inference latency:** Warm single-tool reads complete in ~6–9 s (KV-cache hit + deterministic formatting); cold/prefill and multi-step email-extraction turns take ~40–85 s on CPU.
3. **Simulated Microsoft integrations:** Outlook mailbox, SharePoint policy library, and Teams/Email outbox are local simulations; Graph/Dataverse/Entra ID remain architecture-only.
4. **Carried-forward M5 items (unchanged from M3 approval):** durable goods-receipt operation ID after idempotency expiry (`R21`), independent revalidation of the two corrected M3 medium findings, and targeted M3 hold-panel/audit-label regression coverage.
