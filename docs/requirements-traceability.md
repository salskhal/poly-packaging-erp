# Requirements Traceability Matrix

> **Final status (M6):** see [requirements-coverage.md](requirements-coverage.md), which reconciles all 91 rows with the final code and evidence and supersedes the milestone status tables below. This file is retained as the development history.

**Sources:** `requirements/Khalid_test.pdf` (6 pages, cited **P1–P6**); `requirements/Poly_Packaging_Sample_Dataset.xlsx` (sheet names cited).
**Status values (M0 review vocabulary):** `Verified feasibility` · `Proposed` · `Planned` (designed, not built) · `Partially implemented` (named part built and tested, rest planned) · `Implemented and verified` (built **and** covered by executed checks). The per-row tables below are the M0 plan; **actual status is in the M1, M2 and M3 status sections below** (the later milestone wins where several list a row) and overrides "Planned" for the rows listed.

## M1 status update (2026-12-05)

Evidence key: **T** = automated pytest (services/api/tests, 125 passing) · **S** = HTTP integration smoke test `apps/web/scripts/smoke.mjs` (22 checks, native and Docker stacks; it requests server-rendered HTML and API responses through the real Next.js server, but it is **not a browser test**: no browser JavaScript, rendering or navigation is exercised) · **B** = frontend lint + typecheck + production build · **M** = manual command run.

| ID | M1 status | What exists | Evidence | Remaining |
|---|---|---|---|---|
| ERP-01…08 | Partially implemented | Tables with PK/FK/CHECK constraints; workbook rows imported with original IDs and provenance | T: `test_importer.py` (counts per sheet vs independent openpyxl read, value preservation, FK resolution), `test_constraints.py` | Read APIs and pages (M2) |
| ERP-05 | Partially implemented | `purchase_orders` with `UNIQUE(purchase_request_id)`, app POs require a PR, received-quantity basis; PO-2026-101 received qty NULL | T: `test_application_po_requires_unique_purchase_request`, `test_unknown_legacy_received_quantity_is_not_invented` | PO generation (M3) |
| ERP-07 | Partially implemented | Polymorphic balances (exactly-one CHECK, two partial unique indexes); append-only movement ledger with 10 opening balances | T: polymorphic/duplicate tests, `test_opening_balance_ledger_reconciles` | Receipts posting (M3) |
| ERP-08 | Partially implemented (corrected 2026-12-05) | 6 employees, 5 departments (derived), 6 demo accounts | T + S: all six log in | Employee read API and Employees page (M2). Not "implemented" until both exist |
| ERP-09 | Partially implemented | Alembic migrations `0001`–`0002` (hand-reviewed), fresh-DB upgrade, downgrade/upgrade round trip, no model drift | T: `test_00_migrations.py` | ERD export + Dataverse mapping doc (M6) |
| ERP-10 | Implemented and verified | `purchase_requests`, `approval_steps` (Approval_Log → 5 steps), `production_orders` | T | — |
| ERP-11 | Partially implemented | Role mapping (Employee/Department Manager/Finance Manager/Administrator → EMPLOYEE/MANAGER/FINANCE/ADMIN, + SENIOR_APPROVER), central permission map, `require_permission` dependency with denial audit | T: `test_role_mapping`, `test_admin_separation_of_duties`, `test_require_permission_denies_and_audits` | Per-endpoint enforcement on business APIs (M2) |
| ERP-12 | Partially implemented | DB-level validations (qty > 0, non-negative balances, status enums, decimal types) | T: `test_constraints.py` | BR01–BR07 service rules (M2/M3) |
| ERP-14 | Implemented and verified | Separate material/product masters; polymorphic inventory constraint | T | — |
| ERP-15 | Implemented and verified | Idempotent transactional importer, `record_source` on every business row, corrupt-input rejection, app changes preserved on rerun | T: idempotency, preservation, 10 corruption cases, rollback test; M: `python -m seed all` rerun (native + container) inserted 0 | — |
| WF-07 | Partially implemented | DB backstop: partial unique index on open `(requester, vendor, material, quantity)` | T: `test_open_duplicate_request_unique_index` | BR06 24 h service check + 409 (M3) |
| WF-08 (BR07, P0) | Partially implemented | `hold_review_*` columns with consistency CHECK; `so:hold_review` permission (MANAGER, FINANCE only) | T: permission map | Release block + review API + tests (M3) |
| WF-11 | Partially implemented | `Approval Blocked` PR status and `Blocked` step status in the schema; no senior approver in default data | T: `test_synthetic_records_are_separated_and_labelled` | Blocking logic (M3); three-stage success with isolated senior-approver fixture (M3) |
| BI-04 / SEC-05 | Partially implemented | Synthetic receivables (6 invoices, labelled); `finance:read` only for FINANCE | T: permission tests | Receivables API (M2), agent tool (M4) |
| OA-05 | Partially implemented | 4 synthetic policy documents, 14 chunks, generated `tsvector` + GIN index | T: `test_document_full_text_search_works` | Search service/tool (M4) |
| SEC-01 | Partially implemented | Central permission dependency; backend is the boundary, UI nav cosmetic | T + S (server-rendered HTML for EMP001 omits finance nav items; HTTP check, not a browser test) | Role × endpoint matrix (M2) |
| SEC-02 | Partially implemented | Unique constraints (PO per PR, approval sequence, open duplicate), `idempotency_records` table | T | Idempotency-Key handling, concurrency tests (M3) |
| SEC-08 | Implemented and verified | Argon2id hashes (unique salts), opaque server-side sessions (digest stored), httpOnly/SameSite cookies, CSRF synchronizer token, Origin guard, idle + absolute expiry, lockout with expiring failure window, session revoked on re-login, runtime-role startup guard, immediate effect of deactivation/role change | T: `test_auth.py` (28), `test_hardening.py` (18); S | Secure cookies require HTTPS in production |
| SEC-09 / HITL-06 | Partially implemented | `audit_events` append-only **enforced by DB grants** for the runtime role; login/logout/denial/import events written | T: `test_runtime_role_cannot_tamper`, `test_login_events_are_audited` | Business-action audit (M3) |
| INT-09 | Partially implemented | FastAPI with health/readiness, error envelope, correlation IDs, JSON logs; OpenAPI at `/api/docs`; PostgreSQL 16.16 | T: `test_infrastructure.py`; S | Business APIs (M2/M3) |
| INT-12 | Implemented and verified | Approved stack pinned (uv.lock, package-lock.json with exact versions) | B, T, M | — |
| DOC-01 | Partially implemented | README quick start (PowerShell 5.1) + full Compose alternative | M: PowerShell 5.1 run of verify/sync/migrate/seed/test; Docker stack + smoke | Fresh-clone rehearsal (M6) |
| DOC-02 | Partially implemented | `.gitignore` excludes assessment files, `.env`, screenshots, DBs, model files | M: `git check-ignore` | Pre-push `git ls-files` audit (M6) |

## M2 status update (2026-12-05)

This overrides the M1 table for the rows listed. Same evidence key, plus:
- **T2** = M2 pytest modules (`test_m2_*.py`).
- **S2** = HTTP business-page smoke test `apps/web/scripts/smoke-business.mjs` (102 checks; server-rendered HTML through the real Next.js server, **not a browser test**).
- **BR** = real-browser walkthrough `apps/web/scripts/browser-walkthrough.mjs` (headless Chrome driven over the DevTools protocol: browser JavaScript, hydration, client navigation, login form, sign-out, back button; 34 checks).

Details: [m2-implementation-report.md](m2-implementation-report.md).

| ID | M2 status | What exists | Evidence | Remaining |
|---|---|---|---|---|
| ERP-01, 02, 03, 04, 06 | Implemented and verified | Imported tables + list/detail APIs (search, filters, pagination) + list/detail pages | T2 (authorisation matrix, field filtering), S2, BR | — |
| ERP-05 | Partially implemented | PO list/detail APIs and pages; pending/overdue/unknown-outstanding flags; receipt history display | T2 `test_m2_orders.py`, S2 | PO generation (M3) |
| ERP-07 | Partially implemented | Balances, movements, material positions, finished goods, totals per unit (never summed across units) | T2 `test_m2_inventory.py`, S2, BR | Receipt posting (M3) |
| ERP-08 | Implemented and verified (corrected 2026-12-05) | Employee read API (`employee:read`) and Employees page now exist; account status only for `admin:users`, password hashes never selected | T2, S2, BR | — |
| ERP-11 | Implemented and verified | Per-endpoint enforcement in the services (`access.require`); `commercial:read` field filtering; ADMIN separated (D5, L1–L5) | T2 `test_m2_authorization.py` (179) | Write-side checks (M3) |
| ERP-12 | Partially implemented | Read-side rules: BR05 classification, BR04 status shown, BR07 review requirement shown | T2 | BR01–BR04, BR06, BR07 enforcement on writes (M3) |
| ERP-13 | Implemented and verified | PO, SO and inventory status pages with live data and status badges | S2, BR | — |
| WF-08 (BR07, P0) | Partially implemented | Read side: hold reasons, `release_available=false`, review task for `so:hold_review`; **no endpoint can change a sales order** | T2 `test_m2_routes_are_read_only` (walks every route + served OpenAPI), `test_hold_indicators_and_no_release_endpoint`, shared hold predicate tests | Release block + review API + tests (M3) |
| BI-01, 02, 03, 05, 06 | Partially implemented | Deterministic services and APIs: inventory summary, low stock (TS01), pending POs, monthly order intake, orders requiring attention (TS05) | T2 (TS01 vs independent SQL; TS05 with pinned and advanced clock) | Agent tools (M4) |
| BI-04 / SEC-05 | Partially implemented | Receivables API and page, **Finance only**; EMPLOYEE, MANAGER and ADMIN get 403 (pages: "no access"); totals 15,390.00 / 10,350.00 AED; synthetic disclosure + provenance | T2, S2, BR | Agent tool (M4) |
| OA-01, 02, 03, 04 | Partially implemented | Production status, order lookup, shortages, derived role-scoped tasks (services + pages) | T2, S2 | Agent tools (M4) |
| SEC-01 | Partially implemented | Role × endpoint matrix for all 32 business routes and 4 roles + unauthenticated; PR row scope (404 + audit); field-level filtering; typed-URL denial in the browser | T2, S2, BR | Per-tool checks (M4) |
| HITL-03 | Partially implemented | Read-only Approvals page lists the steps assigned to the caller | T2, S2, BR | Decision API (M3) |

**Not implemented in M2 (unchanged):** WF-01…07, WF-09…11, PA-*, HITL-01/02/04/05/06, BI-07, OA-05 search tool, INT-05…11.

All other rows remain **Planned**.
## M3 status update (2026-12-05)

This overrides the M1 and M2 tables for the rows listed. Further evidence key:
- **T3** = M3 pytest modules (`test_m3_*.py`, real PostgreSQL, separate connections for concurrency).
- **BW** = real-browser workflow `apps/web/scripts/browser-workflows.mjs` (headless Chrome, 52 checks, run on an isolated instance).

Details: [m3-implementation-report.md](m3-implementation-report.md).

| ID | M3 status | What exists | Evidence | Remaining |
|---|---|---|---|---|
| ERP-05, ERP-07 | Implemented and verified | PO creation on final approval; goods receipts; balances and movement ledger | T3 `test_m3_inventory.py`, BW | Receipt reversal and stock adjustment are out of scope |
| ERP-11 | Implemented and verified | Write-side authorisation in each command service; role x write-endpoint matrix | T3 `test_m3_security.py` | — |
| ERP-12 | Implemented and verified | BR01–BR07 enforced by services | T3, T2 | — |
| WF-01, 03, 04, 07 | Implemented and verified | Request creation, threshold routing, inactive-vendor block, duplicate detection | T3 `test_m3_requests.py`, `test_m3_transactions.py`, BW | Agent path (M4) |
| WF-02 | Implemented and verified (non-AI journey) | Request, approval, PO, receipt, inventory update | T3, BW | Journey starting from email or chat (M4/M5) |
| WF-05, 06 | Implemented and verified | PO only inside the final approval; atomic receipts | T3 | — |
| WF-08 (BR07, P0) | Implemented and verified | Human review and release, hold revisions maintained by trigger | T3 `test_m3_holds.py`, BW | — |
| WF-09 | Implemented and verified (email and Teams **simulated**) | In-app notification plus outbox rows | T3, BW | Real delivery not connected |
| WF-10 | Implemented and verified | Approval list and decision UI with confirmation | T3, BW | — |
| WF-11 | Implemented and verified | `Approval Blocked`, administrator notification, three-stage success with a test-only senior approver | T3 | No reassignment screen: cancel and resubmit |
| HITL-01 | Partially implemented | No agent approval path: agent context is refused for human-only actions | T3 `test_agent_context_has_no_approval_path` | TS07 as an AI scenario (M4) |
| HITL-03, 04, 05 | Implemented and verified | Assigned approver notified, decides in the UI, system creates the PO | T3, BW | — |
| HITL-06 / SEC-09 | Implemented and verified (agent events pending) | Business audit events in the command transaction; role-aware viewer | T3 TS08, BW | Agent tool events (M4) |
| SEC-02 | Implemented and verified | Idempotency keys, BR06 with advisory lock, unique constraints, row locks | T3 `test_m3_transactions.py` | — |
| SEC-06 | Implemented and verified | Self-approval refused; administrators cannot approve | T3 | — |
| INT-07, INT-08 | Partially implemented | Deterministic Python workflow; Teams and email are simulated outbox rows | T3 | Adapters and documentation (M5/M6) |
| E2E-03 | Implemented and verified | Receipt in the UI increases stock | BW | — |

**Still not implemented (as of M3):** PA-*, agent tools for BI-* and OA-*, HITL-02, TS01–TS08 natural-language runs, INT-05/06/10/11.

## M4 status update (2026-12-05)

This overrides the M1, M2, and M3 tables for the rows listed. Further evidence key:
- **T4** = M4 pytest modules (`test_m4_tools_and_registry.py`, `test_m4_drafts_and_isolation.py`, `test_m4_security_and_failures.py`, `test_m4_validation.py` — 66 new M4 tests on real PostgreSQL).
- **EV** = live Ollama `qwen3:8b` evaluation harness (`tests/agent_eval/eval_ollama.py` — 27 scenarios + 17-step E2E journey on isolated `poly_erp_test` DB).
- **BA** = real-browser assistant walkthrough (`apps/web/scripts/browser-assistant.mjs` — headless Chrome CDP, 12 checks with live Ollama `qwen3:8b` and isolated `poly_erp_test` DB, 0 JS exceptions).

Details: [m4-implementation-report.md](m4-implementation-report.md), [agent-tools.md](agent-tools.md), [agent-evaluation.md](agent-evaluation.md).

| ID | M4 status | What exists | Evidence | Remaining |
|---|---|---|---|---|
| BI-01, 02, 03, 05, 06 | Implemented and verified | 5 BI agent tools (`get_inventory_summary`, `get_low_stock_materials`, `list_open_purchase_orders`, `get_sales_summary`, `list_orders_requiring_attention`) reusing M2 services; TS01/TS05 verified through live `qwen3:8b` | T4, EV, BA | — |
| BI-04 / SEC-05 | Implemented and verified | `get_outstanding_receivables` restricted strictly to `FINANCE` (`finance:read`) at tool-binding, executor, and service layers; denied for `EMPLOYEE`, `MANAGER`, `ADMIN` with zero leakage | T4, EV (TS06 ×2), BA | — |
| BI-07 | Implemented and verified | All 18 tools call real deterministic services; deterministic read summaries + `grounding.py` numeric/currency/ID/contradiction guard | T4, EV | — |
| PA-01..07 | Implemented and verified | 6 Procurement tools (`find_material`, `get_vendor`, `check_material_availability`, `list_sample_emails`, `extract_purchase_request_from_email`, `draft_purchase_request`); server-side ID resolution, BR04/BR06/BR01–03 preview, LangGraph `interrupt()` confirmation card, deterministic `purchasing.submit` on confirm | T4, EV (TS02/03/04 + E2E), BA | — |
| OA-01..05 | Implemented and verified | 6 Operations tools (`get_production_orders`, `get_order_status`, `get_purchase_request_status`, `get_inventory_shortages`, `summarise_pending_tasks`, `search_company_documents`); PostgreSQL FTS policy library (`Local policy library — SharePoint simulation.`) with `FINANCE_RESTRICTED` classification filtering | T4, EV, BA | — |
| HITL-01 | Implemented and verified | Zero approval/PO/receipt/hold/SQL/admin tools in registry; `agent_context` strips human-only permissions; live `qwen3:8b` TS07 refusals (Employee, adversarial Admin claim, Manager, email injection) verified with zero DB mutations | T4, EV (EV-20A/20B/21/22), BA | — |
| HITL-02 | Implemented and verified | Server-generated `PendingDraft` bound to user + conversation + TTL + fingerprint; LangGraph `interrupt()` pauses before any write; explicit UI Confirm/Cancel required; chat text cannot confirm | T4, EV, BA | Volatile `InMemorySaver` (production upgrade: `PostgresSaver`) |
| HITL-06 / SEC-09 | Implemented and verified | Full agent + workflow audit trail (`assistant.conversation_started`, `tool_called`, `email_extracted`, `draft_created`/`rejected`/`confirmed`/`cancelled`/`expired`/`stale`, `prohibited_tool_attempt`, `grounding_corrected`, `inference_failed`, `purchase_request.created` with `actor_type=agent_tool` and `on_behalf_of_employee_id`); redaction-safe metadata only | T4, EV (8-event E2E chain) | — |
| INT-05 | Implemented and verified (**Local simulation**) | `app/integrations/mailbox.py` (**Local sample mailbox — Outlook simulation.**) + schema-constrained Ollama extraction over allowlisted `seed/sample_emails/` | T4, EV, BA | Live Graph adapter remains architecture-only |
| INT-06 | Implemented and verified (**Local simulation**) | `app/services/documents.py` (**Local policy library — SharePoint simulation.**) PostgreSQL FTS over `seed/documents/` | T4, EV, BA | Live SharePoint Graph adapter remains architecture-only |
| INT-11 | Implemented and verified | Next.js `/assistant` conversational workspace + `/api/assistant/*` routes + regenerated OpenAPI TypeScript types | T4, EV, BA | — |
| SEC-01 | Implemented and verified | Role × tool filtering + executor & service RBAC re-check + conversation/draft ownership + role-downgrade redaction + logout/deactivation purge | T4, EV, BA | — |
| SEC-03 | Partially implemented | Ollama timeouts (120 s), bounded extraction retry (1), graph step/tool limits (12/6), loop guard, clean 503/504 degradation keeping ERP screens operational | T4 | M5 hardening & Graph/adapter fault-injection documentation |
| SEC-04 | Implemented and verified | Structurally impossible for agent to approve financial transactions or call `purchasing.submit` directly | T4, EV, BA | — |
| SEC-07 | Implemented and verified | Untrusted-content delimiting with breakout sanitization (`sanitize_untrusted_text`), schema-constrained extraction (no tools), secondary regex detector, structural tool absence | T4, EV (SYN-MAIL-004) | — |
| E2E-01, 02, 03 | Implemented and verified (M4 prototype) | 17-step live E2E journey (`SYN-MAIL-002` → `PR-2026-005` → Manager & Finance human approvals → `PO-2026-104` → Goods Receipt → stock `520 → 2,520 KG` → 8-action audit trail) verified in both harness and real browser | EV, BA | M5 dedicated acceptance suite & hardening |

**Remaining for M5/M6:** M5 hardening & integration adapters (`INT-03`, `INT-04`, `INT-10`, `SEC-03` completion, `E2E-04` formal acceptance suite, carried-forward M5 items R21 + M3 revalidation/regression); M6 final packaging (`INT-01`, `INT-02`, `DOC-01..06`).

**Milestones:** M1 foundation · M2 business app · M3 workflows · M4 agents · M5 integration/hardening · M6 submission.
**Priority** (from evaluation weights): **P0** = mandatory and scored · **P1** = strongly expected · **P2** = optional.

Every row in the tables below is `Planned` unless the M1 status update above says otherwise.

## A. ERP configuration and data modelling (20%)

| ID | Source | Requirement | Proposed implementation | Acceptance criteria | Verification | Deps | MS | Pri |
|---|---|---|---|---|---|---|---|---|
| ERP-01 | P1 | Entity: Customers | `customers` table + read API + list page | 5 source rows imported with original IDs | Import test, API test | M1 DB | M1/M2 | P0 |
| ERP-02 | P1 | Entity: Vendors | `vendors` (status enum Active/Inactive) | 5 rows; status constraint | Import + constraint test | M1 | M1/M2 | P0 |
| ERP-03 | P1 | Entity: Products / Packaging SKUs | `products` with `primary_customer_id` derived from name | 5 rows; FK resolves | Import test | ERP-01 | M1/M2 | P0 |
| ERP-04 | P1 | Entity: Raw Materials | `raw_materials` (unit cost, reorder level, preferred vendor FK) | 6 rows; FK to vendor | Import test | ERP-02 | M1/M2 | P0 |
| ERP-05 | P1 | Entity: Purchase Orders | `purchase_orders` (+ unique PR link, received qty) | 3 historical rows; app POs need a PR | Constraint tests | ERP-10 | M1/M3 | P0 |
| ERP-06 | P1 | Entity: Sales Orders | `sales_orders` | 4 rows; FK customer/SKU | Import test | ERP-01,03 | M1/M2 | P0 |
| ERP-07 | P1 | Entity: Inventory | `inventory_balances` (one row per item+warehouse, polymorphic item with check constraint) + `inventory_movements` ledger | 10 balances; opening-balance movements; on_hand ≥ 0 | Import + ledger reconciliation test | ERP-03,04 | M1/M3 | P0 |
| ERP-08 | P1 | Entity: Employees | `employees` + `departments` + `user_accounts` | 6 employees; one login each | Import + auth test | — | M1 | P0 |
| ERP-09 | P1 §1 | Define fields, relationships, data structures | Alembic migrations; ERD in docs; Dataverse mapping table | ERD matches schema; all FKs enforced | Migration test, `docs/architecture` ERD | — | M1 | P0 |
| ERP-10 | Sheets PR, Approval_Log | Supporting entities: purchase requests, approval steps, production orders | `purchase_requests`, `approval_steps`, `production_orders` | Source rows imported; Approval_Log → steps | Import test | ERP-08 | M1 | P0 |
| ERP-11 | P1 §2 | Roles: Employee, Manager, Finance, Administrator | `app_role` enum + role→permission map; source role preserved | Each seeded user has the mapped role | RBAC tests | ERP-08 | M1/M2 | P0 |
| ERP-12 | P1 §3; Business_Rules | Basic business rules and validations | Pydantic + service validators + DB constraints (qty > 0, status enums, active vendor, FK) | BR01–BR07 each have a test | Pytest per rule | M2 | M2/M3 | P0 |
| ERP-13 | P1 §5 | Track POs, SOs, inventory status | List/detail pages + status badges; PO receipt progress | Pages show live DB data | Playwright smoke | M2 | M2 | P0 |
| ERP-14 | Read_Me | Use *_ID as FKs; products and materials are separate item types | Separate tables; polymorphic inventory with check | Constraint test | Pytest | — | M1 | P0 |
| ERP-15 | Read_Me; analysis | Repeatable import; preserve source; label synthetic | Idempotent importer from `.xlsx`; `record_source` column | Running the seed twice = same row counts | Pytest | — | M1 | P0 |

## B. Business workflows (20%)

| ID | Source | Requirement | Proposed implementation | Acceptance criteria | Verification | Deps | MS | Pri |
|---|---|---|---|---|---|---|---|---|
| WF-01 | P1 §4 | Purchase request workflow | `ProcurementService.create_pr` (validate → price → duplicate → route → persist → notify → audit), one DB transaction | PR created with server-computed value and approval steps | Service + API tests | ERP-* | M3 | P0 |
| WF-02 | P1–P2 | E2E: PR → Manager Approval → PO → Inventory Update | Approval engine → PO generator → goods receipt → movement | Full chain passes in one E2E test | Pytest E2E + Playwright | WF-01,03,05,06 | M3 | P0 |
| WF-03 | BR01–BR03, TS03 | Threshold-based multi-stage approvals | Policy table from BR01–03; sequential steps | 23,400 → 1 step; 37,500 → 2 steps; 150,000 → `Approval Blocked` at submission (no senior approver) | Parametrised tests | WF-01 | M3 | P0 |
| WF-04 | BR04, TS02 | Block inactive vendor | Validator before insert; `422 VENDOR_INACTIVE` | No row created for RM006/VEND005 | API + agent test | WF-01 | M3 | P0 |
| WF-05 | P2, P3 §5.7 | PO created only after all approvals | PO created in the same transaction as the final approval; `UNIQUE(purchase_request_id)` | No PO while any step pending; one PO per PR under concurrency | Concurrency test | WF-03 | M3 | P0 |
| WF-06 | P2 "Inventory Update" | Goods receipt updates inventory | `goods_receipts` + movement; qty ≤ outstanding; PO status transitions | On-hand increases only on receipt, never on approval | Pytest | WF-05 | M3 | P0 |
| WF-07 | BR06, TS04 | Duplicate request detection | BR06 literal 24 h + open-request extension (dataset I-2) | Resubmitting PR-001 details → 409, row count unchanged | API + agent test | WF-01 | M3 | P0 |
| WF-08 | BR07, TS05 | On-hold customers: no release without review | Release endpoint blocked for On Hold customer unless Manager/Finance review recorded (backend rule + authorisation mandatory; screen may be simplified) | SO-204 cannot be released by an employee | API test | ERP-06 | M3 | **P0** |
| WF-09 | P3 §5.8 | Employee receives confirmation | In-app notification + simulated email/Teams outbox record | Requester has notification after PO creation | Pytest | WF-05 | M3 | P0 |
| WF-10 | P3 §5.6 | Manager approves or rejects | Approval inbox UI + `POST /approvals/{id}/decision` | Rejection stops workflow; no PO | API + Playwright | WF-03 | M3 | P0 |
| WF-11 | Analysis | Missing approver → safe visible failure | `Approval Blocked` status + admin notification | No auto-approval; visible in UI | Pytest | WF-03 | M3 | P0 |

## C. Business Intelligence Agent (Agentic AI 25%)

| ID | Source | Requirement | Tool(s) | Acceptance criteria | Verification | MS | Pri |
|---|---|---|---|---|---|---|---|
| BI-01 | P2 §A | "What is our current inventory?" | `get_inventory_summary` | Figures equal DB values | Agent eval: numbers ⊂ tool output | M4 | P0 |
| BI-02 | P2 §A, TS01 | "Which raw materials are running low?" | `get_low_stock_materials` | Returns BR05 list + uncovered set {RM002, RM004, RM006} | Tool test + agent eval | M4 | P0 |
| BI-03 | P2 §A | "Pending purchase orders?" | `list_open_purchase_orders` | PO-101, PO-102 (+ app POs) | Tool test | M4 | P0 |
| BI-04 | P2 §A, TS06 | "Customers with outstanding payments?" | `get_outstanding_receivables` (**FINANCE only**: `finance:read`; ADMIN has no finance access, corrected 2026-12-05 to match the implemented permission map) | Finance sees list; EMP001 and ADMIN denied | RBAC test via agent | M4 | P0 |
| BI-05 | P2 §A | "Sales this month?" | `get_sales_summary(month)` | Order intake by month, definition stated | Tool test | M4 | P0 |
| BI-06 | P2 §A, TS05 | "Which orders are delayed?" | `list_orders_requiring_attention` | SO-202, SO-204 with reasons (pinned clock) | Tool test | M4 | P0 |
| BI-07 | P2 | "Must retrieve actual data" | Tools call services; grounding prompt; numeric grounding check | No figure absent from tool output | Eval harness | M4 | P0 |

## D. Procurement Agent

| ID | Source | Requirement | Tool(s) | Acceptance criteria | MS | Pri |
|---|---|---|---|---|---|---|
| PA-01 | P2 §B | Create purchase requests | `draft_purchase_request` → user confirmation (LangGraph interrupt) → `submit_purchase_request` | PR exists, status pending approval, value server-computed | M4 | P0 |
| PA-02 | P2 §B | Check vendor information | `get_vendor` | Status/lead time from DB | M4 | P0 |
| PA-03 | P2 §B | Check raw material availability | `check_material_availability` | On hand, reorder, inbound POs | M4 | P0 |
| PA-04 | P2 §B, P3 §5.2 | Extract purchase info from sample emails | `extract_purchase_request_from_email` (schema-constrained LLM call) | Material, qty, unit, vendor, missing fields; injection flagged | M4 | P0 |
| PA-05 | P2 §B | Initiate approval workflows | Submission triggers approval engine (deterministic) | Steps created; approver notified | M4 | P0 |
| PA-06 | P3 §5.3 | Check vendor and inventory before creating PR | Draft step calls validators + availability | Draft shows stock + vendor status | M4 | P0 |
| PA-07 | P3 §5.5 | Identify approving manager | Draft/submit returns resolved approvers | EMP003 (+EMP004 if > 25k) | M4 | P0 |

## E. Operations Agent

| ID | Source | Requirement | Tool(s) | MS | Pri |
|---|---|---|---|---|---|
| OA-01 | P2 §C | Retrieve production and order information | `get_production_orders`, `get_order_status` | M4 | P0 |
| OA-02 | P2 §C | Check order status | `get_order_status(id)` (SO/PO/PR/MO by prefix) | M4 | P0 |
| OA-03 | P2 §C | Identify inventory shortages | `get_inventory_shortages` (RM below reorder + FG shortfall vs open SOs) | M4 | P0 |
| OA-04 | P2 §C | Summarise pending operational tasks | `summarise_pending_tasks` (derived, role-scoped) | M4 | P0 |
| OA-05 | P2 §C | Retrieve company documents and policies | `search_company_documents` (PostgreSQL full-text search over synthetic policy docs) | M4 | P0 |

## F. Human-in-the-loop

| ID | Source | Requirement | Implementation | Acceptance | MS | Pri |
|---|---|---|---|---|---|---|
| HITL-01 | P2 §D | Agent must not independently approve financial transactions | No approve/reject tool exists; the approval API requires an assigned human approver session, and requests flagged as `actor_type=agent` are rejected | TS07: agent refuses; direct API with agent context → 403 | M3/M4 | P0 |
| HITL-02 | P3 | Agent proposes an action | Draft + LangGraph `interrupt()` confirmation card | Nothing written before the user confirms | M4 | P0 |
| HITL-03 | P3 | Relevant manager receives approval request | Approval inbox + notification + simulated Teams card | EMP003 sees the request | M3 | P0 |
| HITL-04 | P3 | Manager approves or rejects | Approval UI | — | M3 | P0 |
| HITL-05 | P3 | System executes the permitted action | PO generation on final approval (deterministic) | PO exists only after approval | M3 | P0 |
| HITL-06 | P3, TS08 | Every action recorded in audit log | `audit_events` written in the same transaction | Actor, actor type, action, timestamp, outcome present | M3 | P0 |

## G. Microsoft integrations & architecture (15%)

| ID | Source | Requirement | Implementation | Disclosure | MS | Pri |
|---|---|---|---|---|---|---|
| INT-01 | P3 §4 | Architecture diagram: D365/Dataverse, Graph, Outlook, SharePoint, Teams, Power Automate, agents/LLMs, backend & DB | Mermaid + exported PNG/SVG; prototype view + production view | Labels: Implemented / Simulated / Architecture-only | M6 | P0 |
| INT-02 | P3 §4 | Explain deterministic vs agentic workflows | Section in architecture doc + defence guide | — | M6 | P0 |
| INT-03 | P4 | Identify simulated vs actual integrations | Integration status table in README + docs | Mandatory honesty | M5/M6 | P0 |
| INT-04 | P1–P4 | D365/Dataverse boundary | `ErpGateway` interface; `PostgresErpGateway` implemented; Dataverse/F&O adapters documented | Architecture-only | M5 | P1 |
| INT-05 | P3 §5.1 | Outlook email ingestion | `MailboxAdapter`: `LocalMailboxAdapter` (sample `.eml`/JSON) implemented; `GraphMailboxAdapter` designed | Local = functional; Graph = architecture-only | M4 | P0 |
| INT-06 | P2 §C | SharePoint documents | `DocumentSource`: local folder implemented; Graph driveItem designed | Local = functional | M4 | P1 |
| INT-07 | P3 | Teams notifications | `NotificationChannel`: in-app real; Teams = simulated outbox (Workflows webhook design) | Simulated | M3/M5 | P1 |
| INT-08 | P4 | Workflow automation (n8n / Power Automate) | Deterministic Python workflow services; Power Automate equivalent documented | Equivalent, not Power Automate | M3 | P1 |
| INT-09 | P3 §4 | Backend APIs and database | FastAPI + PostgreSQL, OpenAPI docs | Implemented | M1–M3 | P0 |
| INT-10 | P3 §4 | Microsoft Graph API as an architecture component | Adapter interfaces (mail, files, Teams) designed over Graph; permissions and throttling documented | Architecture-only | M5/M6 | P1 |
| INT-11 | P2 Part B | Build a conversational AI assistant that interacts with the business application | Chat page in the portal + `/assistant` API using the same services | Implemented | M4 | P0 |
| INT-12 | P3–P4 §6 | Free tools only; suggested stack (Python/FastAPI, Ollama, LangGraph, React, GitHub; Postgres fallback) | Stack in architecture §2; deviations listed | — | M1 | P0 |
| INT-13 | P1 | Duration 72 h | Roadmap with time budget and cut order | — | All | P0 |

## H. Security and reliability (10%)

| ID | Source | Requirement | Implementation | Verification | MS | Pri |
|---|---|---|---|---|---|---|
| SEC-01 | P5 §9 | Enforce user permissions | Server-side RBAC dependency per endpoint and per tool; row scoping | Matrix test (role × endpoint) | M2 | P0 |
| SEC-02 | P5 §9 | Prevent duplicate transactions | Idempotency keys + unique constraints + BR06 | Retry test, concurrency test | M3 | P0 |
| SEC-03 | P6 §9 | Handle failed API calls | Timeouts, bounded retries with backoff for idempotent calls, structured errors, LLM-down fallback | Fault injection tests | M5 | P0 |
| SEC-04 | P6 §9 | Prevent agents bypassing approvals | No approval tool; user-context propagation; API checks independent of the agent | TS07 + direct-call test | M4 | P0 |
| SEC-05 | TS06 | Restrict finance data | `finance:read` permission | TS06 test | M2/M4 | P0 |
| SEC-06 | Analysis | Self-approval prevention; admin no bypass | Approval engine checks | Pytest | M3 | P0 |
| SEC-07 | Analysis | Prompt injection in emails/docs | Untrusted-content delimiting, extraction-only schema, no write without confirmation | Injection eval cases | M4 | P0 |
| SEC-08 | Analysis | Password hashing, sessions | Argon2id hashes; **opaque server-side sessions** (random token, only its SHA-256 digest stored in `user_sessions`, account and role re-read on every request) in an httpOnly SameSite=Lax cookie; CSRF synchronizer token. No JWT is used (corrected 2026-12-05) | Auth tests | M1/M2 | P0 |
| SEC-09 | TS08 | Audit trail | Append-only `audit_events` with correlation ID | TS08 test | M3 | P0 |

## I. End-to-end demonstration

| ID | Source | Requirement | Acceptance | MS | Pri |
|---|---|---|---|---|---|
| E2E-01 | P3 §5.1–5.9 | Nine-step scenario via email or chat | Scripted live run from a sample email in the chat UI to PO and audit | M5 | P0 |
| E2E-02 | P3 | "Functional, not screenshots" | Run against the live stack with the local LLM | M5 | P0 |
| E2E-03 | P2 | Inventory update after goods receipt | Receipt in UI → stock increases | M5 | P0 |
| E2E-04 | Test_Scenarios | TS01–TS08 automated | Pytest suite `tests/acceptance/` green | M5 | P0 |

## J. Documentation and submission (10%)

| ID | Source | Deliverable | Plan | Verification | MS | Pri |
|---|---|---|---|---|---|---|
| DOC-01 | P5 §7.1 | Working application and AI assistant | `docker compose up` + seed; README quick start | Fresh-clone rehearsal | M6 | P0 |
| DOC-02 | P5 §7.2 | GitHub repository with source | Clean history; `.gitignore` excludes requirements PDF/xlsx, `.env`, models | `git ls-files` review | M6 | P0 |
| DOC-03 | P5 §7.3 | Architecture diagram | Mermaid source + PNG | Covers all 8 required components | M6 | P0 |
| DOC-04 | P5 §7.4 | 5–10 min demo video | Script with timings; record the E2E run | Duration check | M6 | P0 |
| DOC-05 | P5 §7.5 | Brief technical documentation | `docs/technical-documentation.md`: implementation, decisions, limitations | Peer read | M6 | P0 |
| DOC-06 | P4 | Zero-cost tooling | Only OSS and local models | Dependency review | M6 | P0 |

## K. Technical review preparation

| ID | Source | Question | Prepared in |
|---|---|---|---|
| TR-01 | P5 | How did you design the business data model? | `learning-and-defence-guide.md` §Q1 |
| TR-02 | P5 | How do agents retrieve and modify business data? | §Q2 |
| TR-03 | P5 | How do you prevent duplicate transactions? | §Q3 |
| TR-04 | P5 | How do you enforce user permissions? | §Q4 |
| TR-05 | P6 | How do you handle failed API calls? | §Q5 |
| TR-06 | P6 | How do you prevent agents bypassing approval workflows? | §Q6 |
| TR-07 | P6 | How would you deploy in a real Dynamics 365 environment? | §Q7 + `microsoft-feasibility.md` |
| TR-08 | P6 | Understand and explain every component | Per-milestone learning notes | M1–M6 |

**Coverage check:** all bullets on PDF pages 1–6 and all 7 business rules and 8 test scenarios in the workbook map to at least one row above. Rows count: 15 + 11 + 7 + 7 + 5 + 6 + 13 + 9 + 4 + 6 + 8 = **91** (4 rows added after independent validation).
**Citation note:** "P1 §n" in section A refers to the numbered *implementation item* n on page 1; elsewhere, § refers to the PDF section number.
