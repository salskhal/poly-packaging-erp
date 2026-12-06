# Risks, Assumptions and Decisions

## 1. Risk register

| ID | Severity | Risk | Blocks M1? | Mitigation | Owner/when |
|---|---|---|---|---|---|
| R1 | **High** | Schedule: ~30 h of usable time for ~28 h of estimated work | No | Scope tiers + cut order (roadmap §3); internal target Mon 09:00 | Ongoing |
| R2 | ~~High~~ Mitigated (M4) | 8B local model unreliability (skips lookups, wrong comparisons, both observed) | No | **Mitigated in M4:** Server-side ID resolution (`purchasing.resolve`), server-generated draft tokens (`PendingDraft`), deterministic summary formatting for read tools, numeric/comparison contradiction guard (`grounding.py`), schema-constrained extraction (`OLLAMA_EXTRACTION_SCHEMA`), and live `qwen3:8b` evaluation harness (`eval_ollama.py`) | Mitigated in M4 |
| R3 | **High** | TS01 and TS04 cannot be reproduced from a literal reading of BR05/BR06 (dataset I-1, I-2). TS05 is reproducible from statuses; only its date-based category depends on the clock (I-14) | No (decision needed by M2/M3) | Documented interpretations D1/D2; tests assert both the literal rule and the extension | M2–M3 |
| R13 | Medium | Demo/test inputs collide with open source PRs under the BR06 extension (e.g. adhesive for EMP002 = PR-2026-004) | No | Distinct demo inputs (roadmap §3) | M4/M6 |
| R4 | Medium | CPU-only latency (3–46 s per turn) hurts the demo | No | Pre-warm, `keep_alive`, progress indicator, concise prompts; optional `qwen3:4b` (D3); edit dead time out of the video | M4/M6 |
| R5 | ~~Medium~~ Closed | Stale PATH in VS Code (docker/ollama not found; image pulls fail) | No | **Resolved 2026-12-05**: after the VS Code restart every tool resolved on PATH in the M1 preflight | Closed in M1 |
| R6 | Low | Node 26 (Active LTS) + Next.js tooling incompatibility | No | Pin Next version | M1 |
| R7 | Medium | Misrepresenting simulated integrations in the demo or docs | No | Disclosure table; wording rule; "SIMULATED" badges in the UI | M5/M6 |
| R8 | Medium | Deadline basis unconfirmed (receipt vs other start) | No | Plan for the earliest plausible deadline | — |
| R9 | Medium | Submitting assessment files/credentials publicly | No | `.gitignore` from M1; pre-push `git ls-files` audit; decision D4 | M1/M6 |
| R10 | Low | LangGraph/langchain-ollama API drift | No | Pin versions; minimal surface (StateGraph, controlled tool executor, interrupt, InMemorySaver) | M4 |
| R14 | ~~High~~ Mitigated (M4) | Model skips lookups and passes names as IDs to write tools (benchmark M1 ❌❌) | No | **Mitigated in M4:** Server-side ID resolution in `draft_purchase_request`; writes execute only via server-stored `PendingDraft` + LangGraph `interrupt()` confirmation; LLM cannot call `purchasing.submit` directly | Mitigated in M4 |
| R15 | ~~High~~ Mitigated (M4) | Model mis-compares numbers / derives wrong status ("850 is above 3000", benchmark G1) | No | **Mitigated in M4:** Tools return computed flags/categories; UI renders trusted structured tool cards directly; deterministic formatting + `grounding.py` numeric/comparison cross-checks suppress contradictions; EV-09 verified against live `qwen3:8b` | Mitigated in M4 |
| R16 | Medium (Mitigated structurally in M4) | Prompt injection and instruction-following are only partially controllable by prompts | No | **Structurally enforced in M4:** No approval/PO/receipt/hold/SQL/admin tools exist; RBAC enforced in tool executor and services; untrusted text delimited with breakout sanitization (`sanitize_untrusted_text`); explicit HITL confirmation + revalidation on submit; live injection tests (`SYN-MAIL-004`, EV-20B, EV-22) passed | Mitigated in M4; hardened in M5 |
| R17 | ~~Medium~~ Mitigated (M4) | Benchmark covers 13 cases × 2 runs on mocked data: it shows feasibility, not production reliability | No | **Mitigated in M4:** Replaced by reproducible live `qwen3:8b` evaluation harness (`eval_ollama.py`) against real LangGraph, real tools, and isolated PostgreSQL (`docs/agent-evaluation.md`) | Mitigated in M4 |
| R18 | Low | Next.js 16.5 with Cache Components is newer than most reference material | No | Followed the bundled version docs; pinned exact versions; lint, typecheck, build and an HTTP login smoke test pass (M1) | M1+ |
| R19 | ~~Medium~~ Closed | Validation residuals deferred past M1: per-page authorisation, grants for new tables, open-duplicate index blocking indefinitely, imported in-flight approvals, ADMIN read scope, PR/PO numbering at year end | No | **Resolved in M2/M3**: page and write authorisation; M3 adds no table, so grants are unchanged; the requester can cancel a stuck request, which releases the open-duplicate block; imported history is validated (D6); numbering uses the business year and global sequences (D8, tested across year end) | Closed in M3 |
| R20 | ~~Medium~~ Closed | A recorded hold release suppressed every later BR07 hold reason (found by the M2 independent validation) | No | **Resolved in M3**: migration 0003 gives each order, customer and product a trigger-maintained `hold_revision`; a review stores the revisions it saw and is stale as soon as any hold is re-applied | Closed in M3 |
| R21 | ~~Medium~~ Closed | Idempotency records expire (7 days by default): an identical partial receipt resent with an expired key could post again while quantity is outstanding | No | **Resolved in M5**: migration 0004 stores each receipt's Idempotency-Key on `goods_receipts.operation_key`, unique per PO (`uq_goods_receipts_po_operation_key`); a replay after expiry returns `409 RECEIPT_ALREADY_POSTED` with the original receipt id and is audited (`goods_receipt.duplicate_prevented`). A physically re-keyed duplicate (new key, same delivery) remains a human-process risk; production would add a delivery-note reference | Closed in M5 |
| R22 | Low | A request in `Approval Blocked` cannot be reassigned in the application | No | Authorised configuration change, then cancel and resubmit (an identical request only 24 hours after the original submission); administrator screen is a later item | Accepted for prototype |
| R23 | Low | Volatile in-memory assistant conversation and LangGraph `InMemorySaver` checkpoint state does not survive API restarts or multi-worker deployments | No | Bounded in-process store (`MAX_CONVERSATIONS_GLOBAL=200`, `MAX_CONVERSATIONS_PER_USER=20`, `MAX_MESSAGES_PER_CONVERSATION=60`), explicit UI persistence notice, safe `409 CONVERSATION_STATE_LOST` on confirm after restart, durable PostgreSQL `IdempotencyRecord` recovery for committed PRs; `PostgresSaver` is the production upgrade | Accepted for prototype (M4) |
| R24 | ~~High~~ Closed | Assistant draft confirmation checked freshness with an unlocked preview, then `purchasing.submit` recomputed price/routing in a separate transaction: a cost or approver change in that window could create a PR on terms the person never confirmed (found in the M5 independent review; reproduced: a draft confirmed at AED 14,100 / 1 stage was written as AED 30,000 / 2 stages) | No | **Resolved in M5**: `ConfirmedTerms` (unit cost, total, vendor id/status, approval levels and approvers) is passed into `submit` and compared with the values derived under row locks inside the writing transaction; any difference refuses with `409 CONFIRMED_TERMS_CHANGED`, writes nothing and is audited. The web form path shows its server-calculated result after submission and approvers see actual values (residual, accepted) | Closed in M5 |
| R25 | ~~Medium~~ Closed | Sign-in form had no `method`: a click before React hydrated (slow network, or any non-localhost dev origin) fell back to a native GET and put the email and password in the URL (address bar, history, server/proxy logs). Present since M1; found by the M5 browser regression | No | **Resolved in M5**: `method="post"` on the form and the Sign in button stays disabled until the client handler is attached (`data-ready`); verified in the server-rendered HTML and by the 34/34 browser walkthrough | Closed in M5 |
| R11 | Low | Docker Desktop / WSL instability on laptop sleep | No | Compose healthchecks (`docker compose ps`); DB volume persists | — |
| R12 | Low | Time-dependent results (SO-203 overdue from 12-06; "this month") | No | Injectable clock; tests pin the date; the demo explains it | M2 |

**Critical risks:** none. **M1 status (2026-12-05):** R5 closed and D1–D4 approved; nothing blocks M2. **M2 status (2026-12-05):** R12 mitigated (pinned and advanced clock tests); R20 added for M3. **M3 status (2026-12-05):** R19 and R20 closed; R21 and R22 recorded. **M5 status (2026-12-06):** R21, R24 and R25 closed with regression tests (`tests/test_m5_hardening.py`). **M4 status (2026-12-05):** R2, R14, R15, R16, R17 mitigated and verified against real Ollama `qwen3:8b` and isolated PostgreSQL; R23 recorded for volatile `InMemorySaver`.

## 2. Assumptions

| ID | Assumption | Basis |
|---|---|---|
| A1 | Deadline = Mon 2026-12-07 12:08 WAT (internal submission-ready target 09:00 WAT); not separately confirmed | 72 h from the reported receipt time |
| A2 | Business time zone Asia/Dubai | AED currency, UAE entities |
| A3 | Purchase request = one material line (as in the source) | Purchase_Requests sheet structure; D365 header/line noted as a production evolution |
| A4 | Approvals are sequential: Manager → Finance → Senior | PR-2026-004 status + Approval_Log |
| A5 | Dept-manager fallback = Procurement manager | PR-2026-003 precedent (dataset I-3) |
| A6 | Inventory snapshot of 2026-12-02 already includes historic receipts | `Last_Updated`, PO-103 date |
| A7 | PO-2026-102 `Open` means 0 received; PO-103 `Received` means fully received | Status semantics |
| A8 | Synthetic AR, documents, emails and user credentials are acceptable if labelled | Read_Me ("candidate may import and build…"; "document the assumption") |
| A9 | Admins administer but neither raise nor approve purchases | Proposed separation of duties |
| A10 | The university Microsoft environment is not usable for development | Reported findings |

## 3. Decisions (approved 2026-12-05 in the M0 review)

| ID | Approved decision | Clarifications recorded |
|---|---|---|
| D1 | `Raw_Materials.Reorder_Level` is the primary material-level BR05 threshold; `Inventory.Reorder_Level` is kept as the warehouse-level minimum | Four computed classifications: sufficient · below reorder, uncovered · below reorder, covered by known inbound PO quantity · below reorder, inbound quantity unconfirmed. Expected on the supplied data: below reorder = RM001, RM002, RM003, RM004, RM006; uncovered = RM002, RM004, RM006; RM003 covered; RM001 inbound unconfirmed (PO-2026-101 remaining quantity unknown). Results must be computed, never hardcoded. **Approved prototype assumption, not a confirmed Stallion rule.** Original workbook values preserved |
| D2 | Synthetic supplements approved (invoices/receivables, policy documents, sample emails, supporting tasks where necessary, demo accounts linked to source employees), all identifiable by `record_source` and documentation | BR06 extension approved (24 h window **or** matching request still open), documented as a prototype extension. Procurement-manager fallback for departments without a designated manager, stored as explicit configuration (`department_approvers`). No senior approver invented; > AED 100,000 must reach a safe blocked state, and a full three-stage approval must be proven with an isolated test fixture. Administrator restrictions and separation of duties approved |
| D3 | Keep the installed `qwen3:8b`; no further model downloads | Investigate `qwen3:4b` only if integrated performance or reliability measurements justify it; zero-cost runtime |
| D4 | Exclude assessment PDF/workbook, personal screenshots, secrets, local databases and model files from Git | Importer, migrations, synthetic data and fixtures are committed; README explains where to place the workbook; repository private; no remote push authorised |

### Original M0 decision summary (for reference)

| ID | Decision | Recommended |
|---|---|---|
| D1 | Low-stock threshold source (TS01) | Material-master reorder level + inbound-PO cover breakdown |
| D2 | Synthetic supplements (AR invoices, policy docs, sample emails, demo credentials) + duplicate-rule extension + dept-manager fallback | Approve, all labelled |
| D3 | LLM model | Keep `qwen3:8b`; optionally approve a `qwen3:4b` download (~2.5 GB) for comparison |
| D4 | Assessment files in the public repo | Exclude; README instructs placing the workbook in `requirements/` |

## 4. Decisions approved in the M1 review (2026-12-05)

| ID | Decision | Milestone | How it is applied |
|---|---|---|---|
| D5 | **Administrator scope.** Administrators administer the application and may inspect necessary operational records. They must not approve financial transactions, create purchase requests where the role design prohibits it, perform financial hold reviews, access unrestricted finance-wide receivables, or escalate their own privileges. Operational read and audit access follows explicit least-privilege policies. Where operational records carry financial information, field-level filtering applies, and restricted information must not leak through summaries, exports, audit metadata or related entities | M2 (read side), M3 (writes) | M2: ADMIN has no `finance:read` and no `commercial:read`; order, cost and value fields are returned as `null` and listed in `restricted_fields`; reports that are values (monthly sales, receivables) are denied outright. See [m2-implementation-report.md](m2-implementation-report.md) §4 |
| D6 | **Imported in-flight approvals.** An imported request may progress only after its imported approval history, the required stages and the current eligibility of the assigned approver have been validated. Previous decisions are not replayed; missing or inconsistent stages are not bypassed | M3 | M2 only displays imported steps and marks them as "eligibility checked at decision time" |
| D7 | **Duplicate requests (approved BR06 extension).** Identical requests stay blocked while the original request is open. Once the original reaches a terminal state, the literal 24-hour rule applies | M3 | The M1 partial unique index already blocks open duplicates |
| D8 | **PR and PO numbering.** The year component comes from the application business clock; the numeric component from globally increasing database sequences. Collisions are prevented. No yearly sequence reset infrastructure in the prototype; the limitation is documented and year-boundary behaviour is tested | M3 | — |
| D9 | **Historical PO-2026-101.** Its unknown historical received quantity is preserved. No outstanding quantity is inferred. Additional receipt posting is blocked until an authorised reconciliation establishes the correct historical quantity | M2 (read side), M3 (receipt block) | M2: outstanding quantity is `null` with `outstanding_known = false`; RM001 is classified "inbound coverage unconfirmed", never "covered" |
| D10 | **Operational tasks** are derived from existing business records. No task table unless a demonstrated requirement makes one necessary | M2 | `GET /api/reports/tasks` derives role-scoped tasks from approval steps, inventory, purchase orders, sales orders, production orders and (Finance only) invoices |

### Least-privilege choices made in M2 where no decision existed

| ID | Choice | Reason |
|---|---|---|
| L1 | Commercial values (order prices and totals, PO and PR values, material unit costs, monthly sales) need the new `commercial:read` permission: EMPLOYEE, MANAGER, FINANCE and SENIOR_APPROVER have it; ADMIN does not | D5 field-level filtering. Business roles use these values in their daily work (the M1 map already gave them `po:read`/`sales:read`). Department-scoped visibility is a production evolution |
| L2 | A purchase request outside the caller's scope returns **404**, not 403, and the denial is audited | Does not confirm that a request exists to someone who may not see it |
| L3 | Manager PR scope = own requests + requests with a step assigned to them + requests from departments they are the configured department approver for (including documented fallback rows). FINANCE and ADMIN keep `pr:read_all` (ADMIN without values) | Matches the approval routing configuration; D5 allows ADMIN to inspect operational records |
| L4 | Employee directory (`employee:read`, all roles) shows identity, department, role and status only. Account fields (`has_account`, `account_active`) need `admin:users`. Password hashes, session data, CSRF digests, lockout counters and login timestamps are never returned | Section 7 of the M2 brief |
| L5 | Reports omit sections the caller may not see rather than returning zero | A zero would be a misleading (and inferable) value |

## 5. Approved prototype decisions from M3 (2026-12-05)

Recorded explicitly as **prototype decisions, not confirmed Stallion company policies**:

| ID | Prototype decision | Rationale |
|---|---|---|
| L6 | Only appropriately authorised Procurement personnel (`receipt:create` + `RECEIVING_DEPARTMENTS`, default `PROCUREMENT`) can post goods receipts | Separates stores/procurement receiving duties from general employee request creation; configurable |
| L7 | Only the requester can cancel their own eligible open purchase request (with a reason) | Allows withdrawing a mistaken or blocked request without granting arbitrary edit authority to other users |
| L8 | No duplicate override (BR06) | Prevents unapproved bypasses of duplicate-request protection |
| L9 | Existing snapshotted approvers may remain assigned, provided their current eligibility and role are revalidated at decision time | Preserves in-flight routing stability while still blocking revoked or ineligible approvers |
| L10 | Blocked purchase requests (`Approval Blocked`) have no reassignment interface in the current prototype | Administrator reassignment UI is deferred beyond prototype scope; cancel and resubmit is used after configuration fixes |

## 6. Carried-forward M5 hardening items

Explicitly deferred to M5 so M4 remained focused on the governed agentic AI layer:

1. **Durable goods-receipt deduplication after idempotency-key expiry (R21):** Investigate a durable receipt operation identifier (e.g., delivery-note reference or permanent uniqueness safeguard) so retries after 7-day idempotency expiry cannot create duplicate physical receipts.
2. **Independent revalidation of two corrected M3 medium-severity findings:** Re-verify the M3 fixes concerning financial information leakage and ineligible approvers.
3. **Targeted M3 regression coverage:** Add targeted regression tests for the hold-panel error handling and audit-label corrections where practical.
