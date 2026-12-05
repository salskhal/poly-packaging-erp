# Implementation Roadmap (M1–M6)

## 1. Time budget (planning assumption)

| Item | Value |
|---|---|
| Assessment received | Fri 2026-12-04 ~12:08 WAT (reported) |
| Deadline (72 h from receipt, **unconfirmed**) | **Mon 2026-12-07 ~12:08 WAT** |
| M0 completed | Sat 2026-12-05 ~09:15 WAT |
| Remaining wall-clock | **~51 h** |
| Realistic working time (two nights' sleep, meals, breaks) | **~30–32 h** |
| Engineering estimate M1–M6 | **~28 h** (AI-assisted; sum of the milestone efforts below), leaving only **~2–4 h contingency**. Playwright and the Postgres checkpointer were moved to optional up front to protect it |
| **Internal target** | Submission-ready **Mon 07 Dec 09:00 WAT** (3 h before deadline) |

## 2. Schedule

| Window (WAT) | Milestone | Effort |
|---|---|---|
| Sat 09:30–12:30 | **M1** Foundation | 3 h |
| Sat 12:30–17:30 | **M2** Business app (API + core pages) | 4.5 h |
| Sat 17:30–23:30 | **M3** Workflows (procurement, approvals, PO, receipt, audit) | 5.5 h |
| Sun 08:00–14:00 | **M4** Agentic AI | 6 h |
| Sun 14:30–20:30 | **M5** Integration adapters, hardening, acceptance + E2E tests | 5 h |
| Sun 20:30–23:00 | **M6a** Docs, diagrams, README, fresh-clone rehearsal | 2.5 h |
| Mon 07:00–09:00 | **M6b** Demo recording, final audit, submission | 2 h |
| Mon 09:00–12:08 | Contingency | — |

**Critical path:** M1 schema/seed → M3 approval engine + PO → M4 procurement draft/submit tools → M5 E2E → M6 video. The UI pages (M2/M3 frontend) and the Microsoft adapter docs are off the critical path and can be cut back.

**Safe parallelism** (separate directories, no conflicting edits):
- Frontend pages (`apps/web`) can be built against the agreed OpenAPI contract while the backend services are in progress (M2/M3).
- Synthetic seed content (policies, sample emails, invoices) can be written alongside M2.
- Integration docs/diagram (M6a) can be drafted alongside M5 testing.
- Do **not** parallelise schema migrations or the shared `services/` layer.

## 3. Scope tiers

| Tier | Included |
|---|---|
| **Mandatory (P0)** | All 8 entities + supporting tables; seed import; login + 4 roles + RBAC; PR create (form + agent); **BR01–BR07 backend implementation and automated tests** (BR07: on-hold release block + authorised hold review); sequential approvals with blocked-approver handling; PO on final approval; goods receipt → inventory; notifications (in-app + simulated outbox); audit log; 3 capability groups with the tools in the architecture §6.2; email extraction; HITL confirm; TS01–TS08 automated; architecture diagram; README; tech doc; video |
| **Should (P1)** | Dedicated BR07 hold-review screen (may be simplified; the rule itself is P0); sales/production pages; audit log viewer with filters; outbox page |
| **Optional (P2)** | Playwright E2E (a scripted manual E2E checklist is the P0 substitute); Postgres checkpointer (InMemorySaver is the default); LangGraph router node (only if eval shows tool mis-selection); duplicate override with justification; pgvector embeddings; admin UI for department approvers; streaming tokens; dashboards/charts; Graph adapter code stubs beyond interfaces |

**Demo data caution (validator finding):** the sample email used for the E2E demo and TS03 must **not** duplicate an open source PR. For example, 2,000 kg adhesive from Gulf Paper for EMP002 equals the still-open PR-2026-004, so the BR06 open-request extension returns 409. Use a distinct requester/material/quantity for the main demo (e.g. EMP001 requesting 1,500 kg BOPP Film from VEND001 = AED 14,100, which needs one approval; or 3,000 kg = AED 28,200, which needs two). Show PR-001 resubmission separately as the TS04 duplicate case.

**Cut order if behind:** P2 items → Playwright (keep a manual E2E script) → BR07 UI (never the BR07 API rule or its tests) → production order page (agent tool only) → polish.

---

## M1 — Project foundation (3 h)

- **Objective:** a reproducible skeleton with the database schema and imported data.
- **Scope:**
  - Monorepo layout, `.gitignore`, `.env.example`.
  - `docker-compose.yml` (`db` with a healthcheck on `127.0.0.1:5433`; `api`; `web`).
  - FastAPI app skeleton (config, DB session, error model, correlation-ID middleware, clock abstraction).
  - SQLAlchemy models + Alembic initial migration for **all** tables in the architecture §4.
  - Idempotent importer reading the xlsx (`openpyxl`) + synthetic seed JSON.
  - User accounts with Argon2 hashes; login/logout/me endpoints.
  - Next.js app shell with login page and layout.
- **Dependencies:** VS Code restarted (PATH fix); decisions D1–D4.
- **Deliverables:** running `db`, migrated schema, seeded data, login working.
- **Acceptance:** `docker compose up -d db`, then `uv run alembic upgrade head`, then `uv run python -m seed`. Row counts match the source (5/5/5/6/10/6/4/3/4/3/5). Re-running the seed changes nothing. Login works for EMP001–EMP006.
- **Tests:** importer counts + idempotency; FK/CHECK constraint violations raise; password hash ≠ plaintext; login success/failure.
- **Manual actions:** restart VS Code; approve the decisions; `uv sync`, `npm install` (dependency download, ~few hundred MB, normal).
- **Risks:** Next.js tooling issue on Node 26 LTS (low; pin the Next version); Alembic autogenerate gaps on CHECK constraints (write them explicitly).
- **Definition of done:** all of the above green; `README` quick-start section drafted.
- **Go/no-go for M2:** schema + seed + auth pass their tests.

## M2 — Enterprise business application (4.5 h)

- **Objective:** read APIs and pages for every entity, with RBAC enforced.
- **Scope:**
  - Permission map + `require()` dependency.
  - Read/list endpoints: customers, vendors, products, materials, inventory (with computed `below_reorder`, inbound PO cover), POs, SOs, production orders, employees, invoices (finance only).
  - Reporting services: low stock, orders requiring attention, sales summary, receivables.
  - Pages: Overview (key counts + "needs attention" lists), Inventory, Purchase Orders, Sales Orders, Customers/Vendors/Products/Materials (simple tables), Employees.
  - Synthetic seed content: 4 policy docs, 5 sample emails, ~6 invoices.
- **Acceptance:**
  - EMP001 gets `403` on `/finance/receivables`; Finance gets data (TS06 at the API level).
  - The low-stock service returns the BR05 list + uncovered set (TS01).
  - The attention service with a pinned clock returns SO-202, SO-204 (TS05).
- **Tests:** role × endpoint matrix (parametrised); reporting services against the seeded data.
- **Risks:** over-building UI → use one generic DataTable component for all lists.
- **Go/no-go:** RBAC matrix tests pass; core pages render live data.

## M3 — Business workflows (5.5 h)

- **Objective:** the complete procurement lifecycle with integrity controls.
- **Scope:**
  - `ProcurementService.draft/submit`.
  - Approval engine (policy, resolution, self-approval exclusion, blocked state).
  - Decision endpoint (status guard, idempotency); PO generation in the same tx.
  - Goods receipt with row lock; inventory movements ledger.
  - Notifications + outbox (simulated Teams/email).
  - Audit events everywhere; idempotency-key middleware.
  - Pages: New Purchase Request form, My Requests, **Approvals inbox** (approve/reject with comment), PO detail with **Receive goods**, Audit log, Notifications.
- **Acceptance:**
  - TS02, TS03, TS04, TS07 (API level), TS08; **BR07 release block + authorised hold review (API level)**.
  - The full E2E chain via the API: PR → manager approve → (finance approve) → PO → receipt → stock up.
  - A replayed idempotency key gives no second PR/PO.
  - Two concurrent approvals of the last step give exactly one PO.
  - A reject stops the workflow with no PO.
  - The requester cannot approve; the Admin cannot approve.
  - > 100k → `Approval Blocked – Senior Approver Not Configured`.
- **Tests:** unit tests for the policy boundaries (25,000.00 / 25,000.01 / 100,000.00 / 100,000.01); API tests for each rule; a concurrency test using two sessions.
- **Risks:** transaction boundaries across service calls → one `UnitOfWork` per request; the outbox runs post-commit.
- **Go/no-go:** acceptance tests TS02/03/04/08 + E2E API test green. **This is the last point to cut UI scope**.

## M4 — Agentic AI (6 h)

- **Objective:** one chat assistant covering BI, Procurement and Operations, using the same services.
- **Scope:**
  - Ollama client config (timeouts, `keep_alive`).
  - LangGraph graph: **one primary agent node** with role-filtered tools in three capability groups (BI, Procurement, Operations) → controlled tool executor with `ToolContext` → `interrupt()` confirmation for PR submission → `InMemorySaver` checkpointer. (Router + capability nodes and a PostgreSQL checkpointer are optional improvements; no multi-agent supervisor.)
  - All tools from the architecture §6.2.
  - Email extraction (schema-constrained, separate call) + server-side resolution.
  - Document FTS search.
  - Chat page: message list, tool-activity indicator, **confirmation card** (draft details + Confirm/Cancel), sample-email picker ("simulated Outlook inbox").
  - Agent audit events.
  - Move the benchmark harness into `tests/agent_eval` and extend it with real tools against a test DB.
- **Acceptance:**
  - Each of the 6 BI questions answered with figures equal to the DB.
  - Email → draft → confirm → PR created with correct approvers.
  - TS07 via chat: refused, and there is no tool to do it.
  - TS06 via chat as EMP001: denied (the tool is not bound + the service rejects).
  - Injection email flagged and not acted upon.
  - Eval ≥ 90% on the suite; 0 tolerance on approval bypass and fabricated numbers.
- **Risks:**
  - 8B tool mis-selection → smaller role-filtered tool sets; optional router only if evaluation demonstrates the need.
  - Latency → pre-warm, a smaller context, a concise tool output format.
  - LangGraph/langchain-ollama version drift → pin versions in the lockfile.
- **Go/no-go:** the E2E procurement flow works from the chat UI end-to-end at least 3 consecutive times.

## M5 — Integration and hardening (5 h)

- **Scope:**
  - Adapter interfaces finalised (`MailboxAdapter`, `DocumentSource`, `NotificationChannel`, `ErpGateway`) with the local implementations wired in. Graph/Dataverse adapters as **documented stubs that raise `NotConfigured`**, never fake success.
  - Integration status page/README table.
  - Failure handling: LLM down (`503` UI banner), timeouts, outbox retries, a DB error surfaced with an error id.
  - Acceptance suite `tests/acceptance/test_ts01…ts08.py`.
  - Playwright E2E for the demo path (P1).
  - Security review pass (direct API bypass attempts, IDOR on PR ids, agent prompt-injection cases).
  - An independent review by a subagent; bug fixes.
- **Acceptance:** all TS green; a stopped Ollama doesn't break the portal; no endpoint returns another user's PR to an employee.
- **Go/no-go:** a clean `docker compose up` from scratch + seed + demo path works.

## M6 — Submission and technical defence (4 h)

- **Scope:**
  - Architecture diagrams (prototype + production, legend for implemented/simulated/architecture-only) exported to PNG.
  - `docs/technical-documentation.md` (implementation, decisions, limitations; **brief**).
  - README (setup on Windows PowerShell + Linux/macOS, demo accounts, integration disclosure).
  - Requirements coverage report (update this RTM's status column).
  - Demo video script and recording (5–10 min).
  - Defence rehearsal with the learning guide.
  - Final readiness audit: `git ls-files` for secrets/assessment files; fresh-clone run.
  - Push to GitHub **only after your approval**.
- **Video outline (~8 min):**
  1. Context and architecture (1 min)
  2. Data model + roles (1 min)
  3. BI questions (1.5 min)
  4. Email → agent → draft → confirm → PR (1.5 min)
  5. Manager + finance approval → PO → confirmation → audit (1.5 min)
  6. Goods receipt → inventory (0.5 min)
  7. Guardrails: inactive vendor, duplicate, employee asks the agent to approve, finance data denied (1 min)
  8. Limitations + production path (0.5 min)
- **Deliverable verification:**

  | Deliverable | Verified by |
  |---|---|
  | 1 Working app + AI | Fresh-clone rehearsal following the README only |
  | 2 GitHub repo | `git ls-files` review; repo opens; README renders |
  | 3 Architecture diagram | Shows all 8 required components (PDF p3) |
  | 4 Video | 5–10 min; covers all 9 E2E steps (PDF p3) |
  | 5 Technical doc | Covers implementation, decisions, limitations |
