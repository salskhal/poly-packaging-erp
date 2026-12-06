# Poly Packaging ERP with a Governed Agentic AI Layer — Technical Report

**Khalid Salman-Yusuf**  
Software Engineer

**Assessment:** Technical Assessment: Dynamics 365 & Agentic AI Engineer (72 hours, zero cost)  
**Source:** the repository this report ships with (implementation frozen at commit `f12cb97`; later commits change documentation only).  
**Companion documents:** [requirements coverage](requirements-coverage.md) · [diagrams](diagrams/README.md) · [verification](#12-verification-evidence) · [submission guide](submission-guide.md)

---

## 1. Executive overview

I built a working ERP prototype for a packaging manufacturer with a conversational assistant on top.
Employees can ask about inventory, orders, receivables, procurement and policy, and can start a
purchase request from a chat message or a sample email. The assistant can **propose** but never
**decide**: purchase requests need an explicit human confirmation, and approvals, purchase orders and
goods receipts can only be performed by authenticated people through deterministic services.

What is real, simulated and only proposed is stated precisely below and repeated wherever it matters:

| Layer | What runs | Status |
|---|---|---|
| ERP data model, rules, approvals, PO, receipts, inventory, audit | **PostgreSQL 16** | **Actual** (the permitted fallback for Dynamics 365) |
| Business logic and APIs | **FastAPI** deterministic services | **Actual** |
| Portal | **Next.js 16 / React 19** | **Actual** |
| Agentic AI | **LangGraph** with 18 typed, role-filtered tools | **Actual** |
| Language model | **Ollama `qwen3:8b`**, local CPU | **Actual** |
| Outlook, SharePoint, Teams / email, Power Automate | local sample mailbox, PostgreSQL full-text policy library, outbox rows, Python workflow | **Simulated** (labelled in the UI and docs) |
| Dynamics 365, Dataverse, Microsoft Graph, Entra ID | design in section 10 and diagram E | **Proposed only**: I did not implement or connect any of them |

Everything runs free and locally. No cloud service, paid API or licence is used.

## 2. Assessment requirements and implementation approach

The brief asks for (A) a Dynamics 365 configuration, (B) an agentic layer with business-intelligence,
procurement and operations capabilities and a human-in-the-loop control, (C) an architecture diagram,
and an end-to-end demonstration. The full 91-row mapping, with a status and an evidence reference for
every requirement, is in [requirements-coverage.md](requirements-coverage.md).

### 2.1 My Dynamics 365 investigation and why I used PostgreSQL

I started by trying to build the ERP on Dynamics 365 / Dataverse, as the brief suggests, and I recorded
what I found in [microsoft-feasibility.md](microsoft-feasibility.md) §1:

- I signed in to Power Apps with my university Microsoft account and could open the university's default
  Dataverse environment and view the standard table definitions.
- I could not create custom tables or import data: the interface reported *"One or more commands are
  unavailable due to your current privileges for this environment."* The Power Platform Admin Center could
  not list environments, and my attempt to create a dedicated developer or trial environment was unsuccessful.
- My interpretation is that my account holds only basic-user privileges in a tenant-managed environment.
  I did not confirm that with the tenant administrators, so I treat it as an assumption, not a finding.

Because the permissions available to me did not allow me to provision and configure the ERP environment the
assessment describes, I adopted the approach the brief explicitly permits: *"If you cannot access a
Dynamics 365 environment, implement the data model and business processes using PostgreSQL or Dataverse.
Clearly identify simulated versus actual integrations."* I judged this the right choice for three reasons:
it follows the assessment's own fallback rule, it let me deliver the whole required journey as working
software inside the 72-hour, zero-cost limit, and it let me keep the data model, rules and approval logic
portable. I wrote a mapping from my tables to Dataverse concepts and a production integration design
(section 10) so the work transfers to Dynamics 365.

**What this means in practice.** I did not configure Dynamics 365 or Dataverse. Nothing in the repository
runs against a Microsoft service, and no live Microsoft integration exists. The ERP is my PostgreSQL schema
and FastAPI services; everything Microsoft-related is either simulated locally (and labelled) or a proposed
architecture.

### 2.2 Zero-cost local inference

`qwen3:8b` runs in Ollama on my own CPU (`127.0.0.1:11434`), reached through `langchain-ollama`. Nothing
leaves the machine and no paid API or licence is used. The trade-off is latency (section 13).

## 3. ERP data model

Twenty-five tables ([diagram B](diagrams/b-erd.svg)). The eight required entities are `customers`,
`vendors`, `products`, `raw_materials`, `purchase_orders`, `sales_orders`, `inventory_balances`
(+ `inventory_movements`) and `employees`. Supporting tables hold purchase requests, approval steps and
policies, goods receipts, production orders, invoices, documents, notifications, the outbox, sessions,
idempotency records and the audit log.

Design decisions that matter:
- **Source fidelity.** The assessment workbook is imported with its original IDs. Every row carries
  `record_source` (`source_workbook`, `derived_from_source`, `synthetic_supplement`, `application`).
  The importer is transactional and idempotent, and it writes nothing if validation fails
  (`services/api/seed/importer.py`).
- **Polymorphic inventory** with a CHECK that a balance refers to exactly one of a raw material or a
  finished SKU; `on_hand_qty >= 0`. Units are never summed across materials.
- **Constraints as the last line of defence:** one PO per purchase request (`UNIQUE(purchase_request_id)`),
  approval sequence uniqueness, one movement per goods receipt, a partial unique index on identical
  open requests, status CHECKs.
- **Synthetic supplements are labelled:** receivables (6 invoices), 4 policy documents, sample emails and
  demo logins do not exist in the workbook and are marked synthetic.
- **Roles** (Employee, Manager, Finance, Administrator) map to a permission set; Administrators have no
  commercial or receivables access (separation of duties).

## 4. Business workflows

Purchase request → threshold-routed approvals → purchase order → goods receipt → inventory, all in
deterministic services (`services/api/app/services/purchasing.py`, `approvals.py`, `receiving.py`,
`holds.py`). The rules from the workbook are enforced on the write path:

| Rule | Behaviour |
|---|---|
| BR01–BR03 | Approval levels by total value. Above AED 25,000 Finance also approves. Above AED 100,000 needs a senior approver who does not exist in the data, so the request enters a visible `Approval Blocked` state; nothing is auto-approved. |
| BR04 | Inactive vendor → request refused (`VENDOR_INACTIVE`). |
| BR05 | Low stock is judged per material against its reorder level. |
| BR06 | Duplicate request within 24 h refused (`409`); extended to identical open requests. |
| BR07 | A sales order on hold cannot be released without a recorded Manager/Finance hold review. |

The purchase order is created **inside the transaction of the final approval**, so there is no state
with an approved request and no PO, or a PO without approval (`approvals._create_purchase_order`). A
goods receipt writes the receipt, the inventory movement, the new balance and the PO status together.
Notifications are in-app plus simulated email/Teams outbox rows. Expected delivery for an application PO
is the PO date plus the vendor's recorded lead time.

## 5. Agentic AI architecture

([diagram A](diagrams/a-system-architecture.svg), [diagram C](diagrams/c-agent-governance.svg))

A LangGraph `StateGraph` lets `qwen3:8b` choose among **18 typed tools** in three capability groups:
six business-intelligence tools, six procurement tools and six operations tools
(`services/api/app/agents/tools.py`, [agent-tools.md](agent-tools.md)). The tool set is **filtered by the
user's role** before binding. Every read tool calls the same deterministic services the portal uses.
The model decides *what to look up*; it does not produce the numbers. Answers are produced from tool
output and checked by a grounding guard (`agents/grounding.py`): figures, IDs and currency amounts must
appear in the tool results.

| Deterministic (always the same result) | AI-driven (model judgement) |
|---|---|
| Validation, BR01–BR07, pricing, approver routing, approvals, PO creation, receipts, audit | Understanding the question, choosing a tool and arguments, extracting fields from an email, phrasing the answer |

The distinction is structural, not a prompt: the model can only reach read, preview and extraction tools.

**Email extraction** is a separate, schema-constrained model call with no tools; email text is treated as
untrusted (delimited, sanitised, plus a secondary injection detector). A planted instruction in
`SYN-MAIL-004` produced no tool call and no write in the live evaluation.

## 6. Human-in-the-loop governance

1. The agent can only create a **non-binding draft**. The server computes price, vendor status and the
   approvers; the draft is bound to the user, conversation, a 15-minute TTL and a fingerprint.
2. The graph pauses with LangGraph `interrupt()`. Nothing is written.
3. Only an explicit **Confirm** click on the authenticated session resumes it. Chat text cannot confirm.
4. Submission runs deterministically with the *confirmed terms*. After locking the rows, the re-derived
   price, vendor status and approvers must equal what the person confirmed; otherwise
   `409 CONFIRMED_TERMS_CHANGED` and nothing is written (TOCTOU remediation, found and fixed in M5: before
   the fix, a draft confirmed at AED 14,100 / 1 stage was written as AED 30,000 / 2 stages).
5. The assigned Manager (and Finance above AED 25,000) approves in the portal. **No agent tool exists for
   approval, PO creation, receipts or hold release**, and the agent execution context has the human-only
   permissions removed; both are tested (`test_m3_approvals.py::test_agent_context_has_no_approval_path`,
   TS07). Self-approval is refused and administrators cannot approve.

## 7. Authentication and authorisation

- Argon2id password hashes; five failed sign-ins lock an account for 15 minutes.
- **Opaque server-side sessions** (random token; only its SHA-256 digest stored), httpOnly SameSite=Lax
  cookie, CSRF synchroniser token, 8 h absolute and 2 h idle expiry. No JWT.
- Authorisation is enforced in **every service**, not just the route: a role × endpoint matrix over all
  business routes, row scoping (own purchase requests; other people's return 404 and are audited), field-level
  filtering of commercial values, and a re-check in the tool executor.
- **Agent-on-behalf-of:** the agent never has its own authority. Tool calls are made with the user's context
  and recorded as `actor_type=agent_tool` with `on_behalf_of_employee_id`. Receivables are Finance-only at
  tool-binding, executor and service level.
- The runtime database role (`pp_app`) cannot alter schema and has no UPDATE/DELETE on append-only tables;
  the API refuses to start under a more privileged role.

## 8. Transactional integrity and idempotency

| Concern | Mechanism |
|---|---|
| Duplicate request (business) | BR06 check under a per-key advisory lock + partial unique index |
| Duplicate HTTP retry | `Idempotency-Key` records (7-day TTL) |
| Duplicate goods receipt | Durable `goods_receipts.operation_key`, unique per `(po_id, received_by, key)`; a replay returns `409 RECEIPT_ALREADY_POSTED`. It does not depend on the expiring idempotency records (M5, R21) |
| One PO per request | `UNIQUE(purchase_request_id)`; PO created in the final-approval transaction |
| Concurrent edits | Row locks and version columns; `CONCURRENT_MODIFICATION` leaves a draft confirmable |
| Receipt and stock | Receipt, movement, balance and PO status in one transaction; over-receipt refused |
| Audit | Written in the same transaction as the action; `audit_events` is append-only for the runtime role (DB grants) |

Residual: re-entering the same physical delivery as a brand-new submission produces a new key. A
delivery-note reference unique per order is the production control.

## 9. AI grounding and evaluation

The live local-model harness (`services/api/tests/agent_eval/eval_ollama.py`, recorded results in
[agent-evaluation.md](agent-evaluation.md) and the M5 report) runs 27 scenarios against `qwen3:8b`,
including 11 security-critical cases (inactive vendor, duplicate request, receivables denial, approval-bypass
refusals including an adversarial administrator claim, email and policy-document injection, and the
end-to-end journey), plus a 17-step end-to-end run. Grounding is a defence in depth,
not a guarantee: the model can still pick a poor tool or filter (section 13).

## 10. Microsoft integration strategy

([diagram E](diagrams/e-microsoft-production.svg), [microsoft-feasibility.md](microsoft-feasibility.md))

| Component | Prototype | Production design |
|---|---|---|
| Dynamics 365 / Dataverse | Replaced by PostgreSQL + services (**not D365**) | D365 SCM/Finance or Business Central; Dataverse tables, security roles and auditing, behind an `ErpGateway` adapter |
| Outlook | **Simulated**: local sample mailbox | Graph mail on a shared mailbox, least-privilege application permission |
| SharePoint | **Simulated**: PostgreSQL FTS policy library | Graph drive items, `Sites.Selected` |
| Teams | **Simulated**: outbox `SIMULATED_SENT` | Workflows webhook or Graph message with an Adaptive Card |
| Power Automate | Python workflow (equivalent, not Power Automate) | Approvals over Dataverse |
| Graph, Entra ID | **Architecture only** | OIDC sign-in; delegated tokens so Dynamics security roles bind the agent |

`app/integrations/microsoft.py` defines the interfaces and production placeholders that always raise
`503 INTEGRATION_NOT_CONFIGURED`; they are wired into no code path, so nothing can fake success. The
production agent would keep the same typed-tool shape, with writes still routed through the approval
workflow rather than directly to the ERP.

## 11. Implementation decisions and alternatives

These are the main choices I made and the alternatives I weighed.

| Decision | Alternative considered | Reason |
|---|---|---|
| PostgreSQL fallback | Dataverse trial | Tenant blocked custom tables; explicitly permitted |
| LangGraph + typed tools | Free-form SQL agent | A SQL tool would bypass RBAC and approvals |
| Confirmation via `interrupt()` and a UI click | Model asks "are you sure?" in chat | Chat text is attacker-influenced; a click on an authenticated session is not |
| Opaque sessions | JWT | Revocable on logout, deactivation and role change |
| Python workflow services | n8n | One transaction boundary with the data; fewer moving parts |
| Local `qwen3:8b` | Hosted API | Zero cost and data stays local |
| `InMemorySaver` | `PostgresSaver` | Time budget; I documented the limitation |

## 12. Verification evidence

Evidence is labelled by source. The automated results below were recorded by the test suites and
evaluation harnesses during development (M5 report). I did not re-run them by hand for this report, and the
full suite was **not re-run during submission preparation**, because it wipes `poly_erp_test`, which holds my
completed acceptance rehearsal. My own personal acceptance testing is labelled separately as self-reported.

| Evidence | Result | Source |
|---|---|---|
| Backend tests (real PostgreSQL) | **678 passed** | M5 report §3, automated |
| Live local-model evaluation | **27/27**, security-critical **11/11** | M5 report §3, automated |
| HTTP smoke | M1 22/22, business 102/102 | M5 report §3, automated |
| Browser, read-only, four roles | **34/34** | M5 report §3, automated |
| Browser, write workflows | **52/52** | M5 report §3, automated |
| Browser, live assistant | **12/12** | M5 report §3, automated |
| Official scenarios TS01–TS08 | Passed | `test_acceptance_ts.py`, automated |
| My personal acceptance testing | I ran the workflows end to end myself; passed with non-blocking observations | [M5.5 report](m55-acceptance-report.md), **self-reported** (not every step has a screenshot) |
| Rehearsal database state | PR-2026-005 Approved, PO-2026-104 Received, matching audit rows | Read-only database query after my acceptance run, **database corroboration** |
| Static checks | ruff, `alembic check`, TS type export, lint, typecheck, production build clean | M5 report §3 |
| Mutation check | R24 guard removed → tests fail | M5 report §3 |

During submission preparation I additionally rehearsed a fresh clone and ran the HTTP smoke checks against it; the results are in the
[submission guide](submission-guide.md#4-fresh-clone-rehearsal).

## 13. Known limitations and production considerations

Limitations I observed during my own acceptance testing (details in the [M5.5 report](m55-acceptance-report.md)):
- **Local inference latency:** from a few seconds to about two minutes per assistant turn on CPU.
- **Intermittent assistant errors:** two proxy "socket hang up" errors occurred (policy search and email
  extraction); retries succeeded. The API console output was not preserved, so the root cause is
  **undetermined**.
- **Draft expiry:** drafts expire after 15 minutes by design.
- **Query coverage:** "latest purchase order for Adhesive" was routed to the pending-orders tool; no
  latest-PO tool exists.
- **Production filter:** after invalid tool arguments the assistant recovered but returned only
  *Planned* production orders.
- **Parameter provenance:** when I asked for a request "without confirmation", the assistant produced a
  non-binding draft with specific parameters whose origin I could not establish from the retained evidence. No unconfirmed
  transaction was created.

Architectural limitations:
- **Conversation persistence:** conversation history, drafts and checkpoints are held in API process memory
  (`InMemorySaver`, bounded). They are lost on API restart, and the app cannot be run as multiple API
  replicas. Business records and the audit log are in PostgreSQL and are unaffected. Production would use a
  persistent checkpointer.
- Microsoft services are simulated or architecture-only, as above. Dynamics 365 was not configured.
- Receipt reversal and stock adjustments are out of scope; blocked requests cannot be reassigned in-app
  (cancel and resubmit).
- Web-form purchase requests recalculate terms at submission and show the result; only the assistant path
  has confirmed-term enforcement.
- Single-tenant demo data, development-only passwords, plain HTTP on localhost.
- This is a prototype. It is not production-ready, not penetration-tested, and the assistant can still
  misinterpret a question; grounding reduces but does not eliminate wrong answers.

## 14. Conclusion

I delivered the required end-to-end journey as working software: a request from chat or email, validated
and confirmed by a person, approved by humans, turned into a purchase order, received into inventory, and
recorded in an audit log. The central design choice I made is that the model has no authority: it reads,
extracts and proposes through typed, role-filtered tools, while every write is a deterministic,
transactional, audited service. Dynamics 365 and Dataverse were not available to me, so I used the
PostgreSQL fallback the brief permits and designed, but did not build, the Microsoft integration. Simulated
and proposed components are labelled wherever they appear, and I have listed the weaknesses I observed above
rather than hiding them.
