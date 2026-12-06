# Requirements Coverage — final reconciliation (M6)

Reconciles the 91-row [traceability matrix](requirements-traceability.md) with the final code and recorded
evidence. The original assessment (`Khalid_test.pdf`, pages P1–P6) is the authoritative source. The
matrix's per-milestone status tables remain as the development history; **this document supersedes them
for the final status.**

**Classes:** **Implemented** · **Fallback** (implemented through the permitted PostgreSQL fallback) ·
**Simulated** · **Architecture only** · **Partial** · **Not implemented**.
**Evidence key:** `T` pytest module under `services/api/tests/` · `EV` live-model harness
(`agent_eval/eval_ollama.py`) · `BR` / `BW` / `BA` browser scripts in `apps/web/scripts/` (walkthrough /
write workflows / assistant) · `S` HTTP smoke · `OWN` my personal acceptance run ([M5.5](m55-acceptance-report.md),
self-reported) · `D` document. Recorded results are those in the M5 report; **none were re-run during submission preparation**.

## Summary

| Class | Rows | Notes |
|---|---|---|
| Implemented | 56 | Includes process and documentation rows (INT-13, TR-01…06, TR-08) |
| Fallback | 24 | The Dynamics 365 configuration and workflow items, delivered in PostgreSQL / Python |
| Simulated | 5 | WF-09 (email/Teams confirmation), OA-05 (SharePoint), INT-05 (Outlook), INT-06, INT-07 (Teams) |
| Architecture only | 3 | INT-04, INT-10, TR-07 |
| Partial | 2 | SEC-03 (Microsoft API failure handling), DOC-02 (publication pending) |
| Not implemented | 1 | DOC-04: demonstration video, to be recorded by me |
| **Total** | **91** | Counted from the per-requirement tables below |

## Mandatory deliverables (PDF section 7)

| # | Deliverable | Status |
|---|---|---|
| 1 | Working application and AI assistant | **Done**, verified, accepted in my own testing; fresh-clone rehearsal in the [submission guide](submission-guide.md) |
| 2 | GitHub repository with source code | **Local repository ready; not yet published** (final public-disclosure review pending) |
| 3 | Architecture diagram | **Done**: [five diagrams](diagrams/README.md), incl. the Microsoft target |
| 4 | 5–10 minute demonstration video | **Not done**: I will record it; [plan ready](demo-recording-plan.md) |
| 5 | Brief technical documentation | **Done**: [technical-report.md](technical-report.md) |

## Per-requirement status

### A. ERP configuration and data modelling (ERP)

| ID | Class | Evidence | Limitation |
|---|---|---|---|
| ERP-01 Customers | Fallback | T `test_importer`, `test_m2_*`; BR | PostgreSQL, not Dynamics 365 |
| ERP-02 Vendors | Fallback | T `test_importer`, `test_constraints`; BR | same |
| ERP-03 Products / SKUs | Fallback | T `test_importer`; BR | same |
| ERP-04 Raw materials | Fallback | T `test_importer`; BR | same |
| ERP-05 Purchase orders | Fallback | T `test_m3_approvals`, `test_m3_inventory`; BW; OWN | same |
| ERP-06 Sales orders | Fallback | T `test_m2_orders`; BR | same |
| ERP-07 Inventory | Fallback | T `test_m2_inventory`, `test_m3_inventory`; BW; OWN (520→2,520 kg) | same |
| ERP-08 Employees | Fallback | T `test_m2_authorization`; BR | same |
| ERP-09 Fields, relationships, structures | Implemented | [Diagram B](diagrams/b-erd.svg) from the live schema; T `test_00_migrations`, `test_constraints`; Dataverse mapping in `microsoft-feasibility.md` §3.2 | Dataverse mapping is design only |
| ERP-10 Supporting entities (PR, approval steps, production orders) | Fallback | T `test_importer`, `test_m3_requests` | |
| ERP-11 Roles Employee/Manager/Finance/Administrator | Fallback | T `test_m2_authorization` (role × endpoint matrix), `test_m3_security` | App roles, not Dynamics security roles |
| ERP-12 Business rules BR01–BR07 | Fallback | T `test_m3_requests`, `test_m3_approvals`, `test_m3_holds`, `test_m3_validation` | BR05 uses material-level reorder level (decision D1) |
| ERP-13 Track PO / SO / inventory status | Fallback | S, BR | |
| ERP-14 *_ID as FKs, separate item types | Fallback | T `test_constraints` | |
| ERP-15 Repeatable import, provenance | Implemented | T `test_importer` (idempotency, corruption, rollback) | |

### B. Business workflows (WF)

| ID | Class | Evidence | Limitation |
|---|---|---|---|
| WF-01 Purchase request workflow | Fallback | T `test_m3_requests`; BW; OWN (PR-2026-005) | Python services, not Dynamics workflow |
| WF-02 PR → approval → PO → inventory | Fallback | T `test_m3_*`; BW 52/52; BA 12/12; OWN | |
| WF-03 Threshold approvals | Fallback | T `test_m3_approvals`; OWN (Manager + Finance) | No senior approver exists: > AED 100,000 is blocked |
| WF-04 Inactive vendor block | Fallback | T `test_m3_requests`; EV | |
| WF-05 PO only after approvals | Fallback | T `test_m3_transactions` | |
| WF-06 Receipt updates inventory | Fallback | T `test_m3_inventory`; OWN | No receipt reversal |
| WF-07 Duplicate detection (BR06) | Fallback | T `test_m3_transactions`; OWN | |
| WF-08 Hold release (BR07) | Fallback | T `test_m3_holds`; BW | |
| WF-09 Employee confirmation | Simulated | T `test_m3_*`; outbox rows | In-app notification is real; email/Teams are `SIMULATED_SENT` |
| WF-10 Manager approves/rejects | Fallback | T `test_m3_approvals`; BW; OWN | |
| WF-11 Missing approver → safe failure | Fallback | T `test_m3_approvals` | No reassignment screen (R22) |

### C–E. Agent capabilities (BI, PA, OA)

| ID | Class | Evidence | Limitation |
|---|---|---|---|
| BI-01 Current inventory | Implemented | T `test_m4_tools_and_registry`; EV-01; BA; OWN | |
| BI-02 Low raw materials | Implemented | EV-02; `test_acceptance_ts` TS01; OWN | |
| BI-03 Pending purchase orders | Implemented | EV-03; OWN | "Latest PO" query not covered (OBS-04) |
| BI-04 Outstanding receivables | Implemented | EV-04/05; `test_acceptance_ts` TS06; OWN | Receivables are synthetic and Finance-only |
| BI-05 Sales this month | Implemented | EV-06 | "Sales" = order intake by order date, labelled as not revenue |
| BI-06 Delayed orders | Implemented | `test_acceptance_ts` TS05; OWN | |
| BI-07 Retrieve actual data | Implemented | T grounding tests; EV 0 unintended mutations | Grounding is a guard, not a guarantee |
| PA-01 Create purchase requests | Implemented | EV TS02–04, EV-24; BA; OWN | Via a confirmed, non-binding draft only |
| PA-02 Vendor information | Implemented | T `test_m4_tools_and_registry` | |
| PA-03 Material availability | Implemented | same | |
| PA-04 Extract from sample emails | Implemented | EV; BA; OWN (SYN-MAIL-002) | Emails are a local simulation; extraction takes 13–35 s locally |
| PA-05 Initiate approval workflows | Implemented | T `test_m4_drafts_and_isolation`; BA | Initiated by the deterministic submit step after human confirm |
| PA-06 Check vendor and inventory first | Implemented | EV | |
| PA-07 Identify approving manager | Implemented | T; BA (approvers in draft card) | |
| OA-01 Production and order info | Implemented | EV-16; OWN | Filter chosen by the model may show only Planned (OBS-05) |
| OA-02 Order status | Implemented | T `test_m4_tools_and_registry` | |
| OA-03 Inventory shortages | Implemented | T; EV | |
| OA-04 Pending operational tasks | Implemented | T | Derived, role-scoped, not a task system |
| OA-05 Company documents and policies | Simulated | T; EV; OWN | PostgreSQL full-text search over synthetic policy documents |

### F. Human-in-the-loop (HITL)

| ID | Class | Evidence | Limitation |
|---|---|---|---|
| HITL-01 Agent cannot approve | Implemented | T `test_m3_approvals::test_agent_context_has_no_approval_path`, `test_m4_security_and_failures`; EV TS07; `test_acceptance_ts`; OWN | |
| HITL-02 Agent proposes | Implemented | T `test_m4_drafts_and_isolation`, `test_m5_hardening`; BA; OWN | Drafts expire at 15 min; volatile memory |
| HITL-03 Manager receives request | Implemented | T `test_m3_approvals`; BW | Notification in-app; Teams simulated |
| HITL-04 Manager approves/rejects | Implemented | T; BW; OWN | |
| HITL-05 System executes permitted action | Implemented | T `test_m3_approvals` (PO in final-approval transaction) | |
| HITL-06 Audit log | Implemented | T TS08, `test_hardening`; OWN + DB corroboration | |

### G. Integrations and architecture (INT)

| ID | Class | Evidence | Limitation |
|---|---|---|---|
| INT-01 Architecture diagram | Implemented | `docs/diagrams/` A–E, rendered SVG/PNG | Microsoft target is a proposal |
| INT-02 Deterministic vs agentic | Implemented | Technical report §5, defence guide | |
| INT-03 Simulated vs actual identified | Implemented | README, report §1/§10, `microsoft.py` status table | |
| INT-04 D365/Dataverse boundary | Architecture only | `integrations/microsoft.py` interfaces; T `test_m5_hardening` | Production adapters raise `503 INTEGRATION_NOT_CONFIGURED` |
| INT-05 Outlook ingestion | Simulated | T; EV; BA | Local sample mailbox |
| INT-06 SharePoint documents | Simulated | T; EV | Local policy library |
| INT-07 Teams notifications | Simulated | T `test_m3_*` | Outbox rows only |
| INT-08 Workflow automation | Fallback | T `test_m3_*` | Python services, not Power Automate or n8n |
| INT-09 Backend APIs and database | Implemented | T `test_infrastructure`; S; `/api/docs` | |
| INT-10 Microsoft Graph | Architecture only | `microsoft-feasibility.md`, diagram E | No Graph call exists |
| INT-11 Conversational assistant | Implemented | BA 12/12; OWN | |
| INT-12 Free tools / suggested stack | Implemented | `uv.lock`, `package-lock.json`, report §2 | |
| INT-13 72-hour duration | Implemented | Roadmap | Process requirement; deadline assumed, not confirmed |

### H. Security and reliability (SEC)

| ID | Class | Evidence | Limitation |
|---|---|---|---|
| SEC-01 Enforce permissions | Implemented | T `test_m2_authorization` (role × endpoint), `test_m4_*`; BR; OWN | |
| SEC-02 Prevent duplicates | Implemented | T `test_m3_transactions`, `test_m5_hardening`; OWN (BR06) | Re-keyed physical duplicate receipt (residual) |
| SEC-03 Handle failed API calls | Partial | T `test_m4_security_and_failures` (Ollama down/timeout → 503/504, ERP stays up) | Local model/DB failures handled; Microsoft API retry design is documentation only; OBS-01 cause undetermined |
| SEC-04 Agents cannot bypass approvals | Implemented | T; EV TS07; OWN (confirmation bypass) | |
| SEC-05 Restrict finance data | Implemented | TS06; OWN | |
| SEC-06 Self-approval / admin bypass | Implemented | T `test_m3_approvals`, `test_m3_security` | |
| SEC-07 Prompt injection | Implemented | T `test_m4_validation`; EV (SYN-MAIL-004, policy injection) | Mitigation, not elimination |
| SEC-08 Passwords and sessions | Implemented | T `test_auth`; R25 fix verified in browser | Local HTTP only; cookie `Secure` off in dev |
| SEC-09 Audit trail | Implemented | T TS08, `test_hardening` (append-only grants) | |

### I–J. End-to-end and documentation

| ID | Class | Evidence | Limitation |
|---|---|---|---|
| E2E-01 Nine-step scenario | Implemented | EV-24 (17-step), BA, OWN | Step 8 confirmation is in-app plus simulated email |
| E2E-02 Functional, not screenshots | Implemented | live stack with local model | |
| E2E-03 Inventory after receipt | Implemented | BW; OWN | |
| E2E-04 TS01–TS08 | Implemented | `test_acceptance_ts.py` | |
| DOC-01 Working application | Implemented | README; fresh-clone rehearsal in [submission guide](submission-guide.md) | Needs the workbook (not in Git) and local Ollama |
| DOC-02 GitHub repository | Partial | Local repository clean and audited | Not published: awaiting the final disclosure review |
| DOC-03 Architecture diagram | Implemented | `docs/diagrams/` | |
| DOC-04 Demonstration video | Not implemented | [Recording plan](demo-recording-plan.md) | I will record it |
| DOC-05 Technical documentation | Implemented | [technical-report.md](technical-report.md) | |
| DOC-06 Zero-cost tooling | Implemented | Open-source stack, local model | |

### K. Technical review preparation (TR)

| ID | Class | Evidence | Limitation |
|---|---|---|---|
| TR-01…TR-06 | Implemented | [learning-and-defence-guide.md](learning-and-defence-guide.md) Q1–Q6; report §3, §5–8 | Preparation material, not tested knowledge |
| TR-07 Deploy in a real D365 environment | Architecture only | `microsoft-feasibility.md`, diagram E, defence guide Q7 | Design only |
| TR-08 Explain every component | Implemented | Per-milestone reports | I must be able to explain each component; see the defence guide |
