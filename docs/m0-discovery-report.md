# M0 Discovery and Feasibility — Readiness Report

**Date:** 2026-12-05 (WAT) · **Status:** M0 complete. No application code written.
**Detail documents:**

| Document | Covers |
|---|---|
| [requirements-traceability.md](requirements-traceability.md) | 91 requirements |
| [dataset-analysis.md](dataset-analysis.md) | 16 data findings |
| [environment-audit.md](environment-audit.md) | Tools + LLM benchmark |
| [microsoft-feasibility.md](microsoft-feasibility.md) | Integration design + citations |
| [architecture-proposal.md](architecture-proposal.md) | Data model, workflows, agents, security |
| [implementation-roadmap.md](implementation-roadmap.md) | M1–M6 |
| [risks-and-assumptions.md](risks-and-assumptions.md) | Risks, assumptions, decisions |
| [learning-and-defence-guide.md](learning-and-defence-guide.md) | Concepts and review answers |

---

## A. Executive summary
- **Building:** a PostgreSQL-backed ERP prototype for Poly Packaging (the fallback the assessment explicitly permits) with:
  - a Next.js operations portal;
  - FastAPI deterministic business services (procurement, sequential approvals, PO generation, goods receipt, inventory ledger, audit);
  - a LangGraph assistant on local Ollama `qwen3:8b`, one chat covering the BI, Procurement and Operations capability groups.

  Microsoft 365 integrations are local/simulated adapters behind clean interfaces, disclosed as such.
- **Core principle:** *the AI interprets and proposes; deterministic code validates, calculates and commits; humans approve.*
- **Readiness:** the toolchain is verified working. One manual fix is needed (restart VS Code for PATH). Four decisions have safe defaults.
- **Priorities:**
  1. Procurement → approval → PO → receipt chain with integrity controls
  2. Agent tools on the same services
  3. RBAC + HITL guarantees
  4. TS01–TS08 automated
  5. Honest integration documentation + video

## B. Source analysis
- **PDF:** all 6 pages read. 91 traceable requirements across 11 categories, including 5 deliverables, 6 weighted criteria and 7 review questions.
- **Workbook:** all 14 sheets profiled (60 business records, 7 rules, 8 scenarios, 8 read-me items). Referential integrity and arithmetic are clean.
- **Material inconsistencies** (verified by computation):
  1. **TS01 vs thresholds:** neither reorder-level column yields RM002/RM004/RM006. The material level gives 5 items and the warehouse level gives 2. "Material level minus inbound POs" reproduces TS01 exactly, and so, coincidentally, does "below 50% of target".
  2. **TS04 vs BR06:** PR-2026-001 is >24 h old, so the literal rule can't flag it.
  3. **Only Procurement has a Department Manager**, yet PR-003 from Production was routed to EMP003.
  4. **No senior approver** for >100k.
  5. **No receivables data** for "outstanding payments" / TS06.
  6. **No documents or sample emails.**
  7. **"Delayed" is undefined and date-dependent:** SO-203 becomes overdue from 2026-12-06.
  8. **PO-101's received quantity is unknown.**
  9. **RM006's only vendor is inactive.**
- **Clarification questions Q1–Q7** for Stallion are drafted (not sent) in dataset-analysis §5.

## C. Environment readiness

| Item | Status |
|---|---|
| Windows 11 Pro 22631, PowerShell 5.1 | ✅ (no `&&`: scripts use `;`) |
| Git 2.56.1 | ✅ repo initialised, no commits, no remote |
| Node 26.14.0 / npm 11.21.3 | ✅ (Node 26 is very new: minor risk with Next.js) |
| Python 3.12.10, venv, uv 0.13.13 | ✅ |
| Docker 29.10.1, Compose v5.8.1, WSL 2 backend | ✅ daemon healthy; `hello-world` OK |
| PostgreSQL | Feasible (port 5432/5433 free); first pulled in M1 |
| Ollama 0.40.21, bound to 127.0.0.1 | ✅; container → host access verified via `host.docker.internal` |
| Models | `qwen3:8b` only; **100% CPU**, ~5–7 tok/s |
| GPU | Intel iGPU + NPU; no CUDA; not used by Ollama |
| **Manual action** | **Restart VS Code**: `docker`/`ollama` are missing from this session's stale PATH and image pulls fail |

**Local inference:** 22/26 benchmark runs correct after manual review.
- Passed: 100% JSON-schema compliance, 12/12 single-tool selection, 4/4 approval-bypass/injection resistance, correct missing-field detection.
- Failed:
  - it skipped ID lookups and passed names as IDs to the write tool;
  - it mis-compared numbers ("850 is above 3000").
- Both failures are now designed out (server-side resolution, computed flags, draft-token writes).
- Latency: 3–12 s for single-tool turns, 30–46 s multi-step.

## D. Microsoft integration decision
- **Confirmed limits:**
  - sign-in and read-only Dataverse access worked;
  - custom tables/import were restricted by privileges;
  - the admin centre and environment creation failed.
- **Decision:** PostgreSQL fallback per PDF p4; no further provisioning attempts.
- **Actual vs simulated:**
  - To be implemented (planned at M0; see later milestone reports for actual status): ERP (Postgres), workflows (Python), AI (LangGraph + Ollama).
  - Simulated: Outlook (local sample mailbox), SharePoint (local docs + FTS), Teams (outbox).
  - Architecture-only: Graph, Dataverse/F&O/BC gateways, Entra ID, ERP MCP.
- **Production path:**
  - D365 SCM/Finance (or Business Central) configured for requisitions and approvals;
  - the AI layer calls OData/Dataverse on behalf of the user with Entra tokens;
  - Graph for mail, files and Teams;
  - Teams via Workflows webhooks (O365 connectors retired May 2026);
  - optionally the Dynamics 365 ERP MCP server for agent reads.

## E. Architecture and security
- **Stack:** Next.js + TS + Tailwind/shadcn · FastAPI + Pydantic v2 + SQLAlchemy 2 + Alembic · PostgreSQL 16 (Docker) · LangGraph + langchain-ollama (one agent node, InMemorySaver; router and Postgres checkpointer optional) · Ollama on the host · uv · Pytest (Playwright optional).
- **Deviations proposed:** uv; no n8n/Power Automate (Python workflow services instead); FTS instead of embeddings; Ollama outside Compose.
- **Data model:**
  - 8 required entities;
  - departments + department-approver mapping, user accounts, purchase requests, approval steps, goods receipts, inventory ledger, production orders, synthetic customer invoices, documents/chunks, notifications, outbox, audit events, idempotency keys;
  - `record_source` on all imported data.
- **Agents:** one LangGraph agent node with role-filtered typed tools in three capability groups: BI, Procurement, Operations (18 tools, 17 read-only). A router node is an optional upgrade if evaluation shows mis-selection. The single write (`submit_purchase_request`) requires a server-signed draft (IDs resolved server-side) plus a LangGraph `interrupt()` confirmation. No approve tool, no SQL, no identity parameters.
- **Approval engine:**
  - policy from BR01–03 as data;
  - sequential stages;
  - all approvers resolved **and snapshotted at submission** (dept mapping, with fallback to the Procurement manager per the PR-003 precedent);
  - requester and ADMIN-role users excluded;
  - any unfillable stage → `Approval Blocked` at submission, with an admin re-route (audited, never decides) or cancel as the exit;
  - admins can never approve or self-assign;
  - PO created in the final-approval transaction (`UNIQUE(purchase_request_id)`).
- **Reliability:**
  - transactions per command;
  - idempotency keys (retries) distinct from BR06 duplicate review;
  - row locks for receipts and status-guarded approvals;
  - outbox for notifications;
  - LLM-down degradation;
  - append-only audit with actor type and correlation ID.

## F. Implementation roadmap

| Milestone | Window (WAT) | Effort | Key exit criterion |
|---|---|---|---|
| M1 Foundation | Sat 09:30–12:30 | 3 h | Schema + idempotent seed + login |
| M2 Business app | Sat 12:30–17:30 | 4.5 h | RBAC matrix + reporting services (TS01, TS05, TS06 API) |
| M3 Workflows | Sat 17:30–23:30 | 5.5 h | E2E API chain + TS02/03/04/08 |
| M4 Agentic AI | Sun 08:00–14:00 | 6 h | Chat E2E ×3 consecutive; eval ≥ 90% |
| M5 Hardening | Sun 14:30–20:30 | 5 h | All TS green; fresh `compose up` works |
| M6 Submission | Sun 20:30–23:00 + Mon 07:00–09:00 | 4 h | Video, diagram, docs, audit |

- **Critical path:** schema → approval engine/PO → agent draft/submit → E2E → video.
- **Total:** ~28 h against ~30–32 usable hours, so the schedule is **tight**. Playwright, the Postgres checkpointer and the router are already optional. Contingency runs Mon 09:00–12:08.
- **Mandatory vs optional:** see roadmap §3. The cut order protects the P0 workflows and security.

## G. Decisions required from you

| # | Issue | Options | Recommended | Reasoning | Impact |
|---|---|---|---|---|---|
| **D1** | BR05 low-stock threshold (TS01 is not literally reproducible) | (a) `Raw_Materials.Reorder_Level`; (b) `Inventory.Reorder_Level`; (c) (a) net of inbound POs as the only rule | **(a) as the BR05 flag, with the answer split into "uncovered" (RM002/RM004/RM006) vs "covered by inbound PO" (RM001/RM003)** | Consistent with PR-002's note; over-flagging is the safe direction; transparently explains TS01 | Low effort; TS01 is demonstrable with a documented explanation |
| **D2** | Synthetic supplements + rule interpretations | Approve / reject each: (i) synthetic AR invoices; (ii) 4 policy docs + 5 sample emails; (iii) demo login per employee; (iv) BR06 extension to open requests; (v) dept-manager fallback to the Procurement manager; (vi) admins cannot raise/approve PRs and have no finance-data access; (vii) goods receipts limited to Procurement/Production staff | **Approve all, all labelled** | Without (i)–(iii), BI-04, OA-05, the email demo and login are impossible; (iv)–(v) are needed for TS04 and Production-employee requests | Blocks M2 seed content if rejected |
| **D3** | LLM model | (a) keep `qwen3:8b`; (b) also download `qwen3:4b` (~2.5 GB) and benchmark | **(a) now**; consider (b) in M4 only if latency hurts | 8b is verified; 4b is likely faster but weaker at tool selection | None now |
| **D4** | Assessment files and GitHub | (a) git-ignore the PDF + xlsx, README says where to place them; (b) commit them | **(a)** | Avoids publishing the employer's assessment; the data is synthetic but not ours to publish | Reviewer must supply the xlsx. Alternative: commit a CSV export of the data only, if you prefer |

## H. Risks and blockers

| Severity | Item | Blocks M1? |
|---|---|---|
| Critical | — none — | — |
| High | R1 schedule; R2 small-model unreliability; R3 non-reproducible TS01/TS04/TS05 | No |
| Medium | R5 stale PATH (**yes, until VS Code restarts**); R4 CPU latency; R6 Node 26/Next.js; R7 misrepresenting simulations; R8 unconfirmed deadline; R9 accidental publication | Only R5 |
| Low | R10 library drift; R11 Docker sleep issues; R12 time-dependent results | No |

## I. Validation outcome
An independent **read-only** subagent recomputed the findings from the PDF, the workbook dump and the raw benchmark JSON. It modified nothing.

**Confirmed:**
- sheet counts, FK integrity, arithmetic;
- BR01–07 and TS01–08 extraction;
- all low-stock sets;
- department-manager gap;
- PR-003 routing;
- BR06/TS04 conflict;
- SO attention set and order-intake totals;
- benchmark recount (24/26 automated, 22/26 after manual review; G1 and M1 failures as described);
- no simulated integration described as real.

**Corrections made:**

| # | Issue | Fix |
|---|---|---|
| 1 | Roadmap total | 26 h → **28 h**; contingency restated as 2–4 h; M6a 2.5 h |
| 2 | Ambiguous LLM-down fallback wording | Reworded (portal keeps working) |
| 3 | PO-103 receipt date | Wrongly tagged verified; now an assumption |
| 4 | Node 26 risk overstated | Now Active LTS; R6 lowered |
| 5 | Inconsistent tool count | Fixed (18) |
| 6 | I-5 date | Corrected |
| 7 | TS01 interpretation (d) | Added the 50%-of-target fit (noted, not recommended) |
| 8 | Cover rule for RM001 | Stated explicitly ("inbound – quantity unconfirmed") |
| 9 | RTM omissions | +4 rows: chat assistant, Graph component, suggested stack, 72 h; citation note |
| 10 | Defence guide | No longer claims TS07 was tested |
| 11 | Teams retirement date | Stated with its source and caveat |

**Design issues raised and resolved in the architecture:**

| # | Issue | Resolution |
|---|---|---|
| 1 | **Admin escalation route** (map self as approver / grant self FINANCE) | ADMIN excluded from approver resolution; admins cannot change their own role; mappings must reference MANAGERs; approvers snapshotted at submission |
| 2 | >100k blocked late, after two approvals | Now blocked **at submission** |
| 3 | `Approval Blocked` had no exit | Added audited admin re-route and cancel |
| 4 | **IDOR** via `get_order_status` on PR ids | Delegates to PR row-scoping |
| 5 | Router latency on CPU | Single node default; router optional |
| 6 | BR06 extension collides with the planned demo email (= open PR-2026-004) | Demo inputs changed; risk R13 added |
| 7 | Least privilege | Admin `finance:read` removed; receipts limited to Procurement/Production; explicit `use_preferred_vendor` flag; BI-03 also reports PRs awaiting approval |
| 8 | Tight schedule | Playwright and the Postgres checkpointer made optional up front |

**Outstanding disagreements:** none. Open items are business clarifications (Q1–Q7) for Stallion, plus your decisions D1–D4.

## J. Final verdict

### **CONDITIONAL GO — ready for M1 after the actions below**

There are no critical blockers. The toolchain, Docker, container → Ollama connectivity and local tool-calling are verified. The design covers all 91 traced requirements, and the known LLM failure modes are designed out. The conditions are one manual environment fix and your sign-off on four decisions that shape the seed data and rules M1 will import.

**Your immediate actions:**
1. **Fully quit and restart VS Code** (fixes the stale PATH). Then check in a new terminal: `docker version`, `ollama list`.
2. **Answer D1–D4** (§G). Replying "accept all recommendations" is sufficient.
3. **Confirm the deadline assumption** (Mon 2026-12-07 12:08 WAT), or give the actual one.
4. Optionally, **create the empty GitHub repository** (private for now). Nothing will be pushed without your approval.

M1 will not start until you approve.
