# Architecture Proposal — Poly Packaging ERP Prototype + Agentic AI Layer

**Status:** M0 proposal, corrected after the M0 review (2026-12-05). Status vocabulary: *Verified feasibility*, *Proposed*, *Planned*, *Implemented and verified*. Unless a statement says otherwise it is **Planned**. What was actually built is recorded in [m1-implementation-report.md](m1-implementation-report.md), [m2-implementation-report.md](m2-implementation-report.md) and §8 below.
Related: [dataset-analysis.md](dataset-analysis.md) (data issues I-1…I-16), [microsoft-feasibility.md](microsoft-feasibility.md) (integration design), [environment-audit.md](environment-audit.md) (LLM benchmark).

---

## 1. What we are building

This is a PostgreSQL-backed ERP prototype (the fallback the assessment permits, PDF p4) for Poly Packaging. It has three parts:
- **Web portal**: role-aware operational screens.
- **Deterministic business services**: procurement, approvals, purchase orders, goods receipt, inventory, audit.
- **Conversational AI assistant**: one chat interface, three capability groups (BI, Procurement, Operations), running on a local Ollama model.

The AI interprets requests and calls typed tools. The services decide, validate, calculate and commit. Humans approve.

```mermaid
flowchart LR
  subgraph Browser
    UI[Next.js portal<br/>pages + AI chat]
  end
  subgraph API[FastAPI service]
    AUTH[Auth + RBAC<br/>dependency]
    REST[REST routers]
    AG[LangGraph agent<br/>BI · Procurement · Operations tool groups]
    TOOLS[Typed tool layer<br/>user context, permission check]
    SVC[Domain services<br/>Procurement · Approval · PO · Receipt<br/>Inventory · Reporting · Docs · Notify · Audit]
    ADP[Integration adapters<br/>Mailbox · Documents · Notifications · ErpGateway]
  end
  DB[(PostgreSQL 16<br/>ERP schema + audit + FTS)]
  LLM[Ollama on Windows host<br/>qwen3:8b, 127.0.0.1:11434]
  UI -- cookie session --> AUTH --> REST --> SVC
  AUTH --> AG --> TOOLS --> SVC
  AG -- chat / tools / JSON schema --> LLM
  SVC --> DB
  SVC --> ADP
  ADP -. local files / outbox<br/>(simulated M365) .-> DB
```

## 2. Technology stack

| Layer | Choice | Version target | Why | Alternatives considered |
|---|---|---|---|---|
| Frontend | Next.js (App Router) + React + TypeScript + Tailwind | Next 15/16, Node 26 | Your strongest stack, so the fastest path to a credible portal | Vite SPA (marginally simpler; Next proxy rewrites solve cookies/CORS better) |
| UI kit | shadcn/ui (copied components) + TanStack Table | latest | Accessible primitives, no runtime lock-in | MUI (heavier) |
| Backend | Python 3.12 + FastAPI + Pydantic v2 | 3.12.10 verified | Suggested stack; LangGraph is Python-first | ASP.NET Core (no LangGraph parity) |
| ORM / migrations | SQLAlchemy 2.x + Alembic | — | Standard, explicit transactions, `SELECT … FOR UPDATE` | SQLModel (thinner docs for advanced constraints) |
| DB | PostgreSQL 16 in Docker | `postgres:16-alpine` | Constraints, row locks, full-text search, LangGraph checkpointer | Dataverse (not accessible) |
| Agents | LangGraph + `langchain-ollama` | pinned in M4 | Suggested; graph state, `interrupt()` for HITL; `InMemorySaver` checkpointer initially | Hand-rolled loop (less to defend for "agentic") |
| LLM | Ollama `qwen3:8b` (installed) | Ollama 0.40.21 | Verified tool calling + schema output locally (see benchmark) | `qwen3:4b` (faster, not installed; needs approval) |
| Auth | Local username/password, Argon2id (`pwdlib`), **opaque server-side session** (token digest in `user_sessions`) in an httpOnly SameSite=Lax cookie, 8 h absolute / 2 h idle expiry, synchronizer CSRF token | — | *Implemented and verified in M1.* Privileges are re-read from the database on every request, so deactivation and role changes apply immediately (a JWT would carry stale role claims until expiry) | JWT (rejected: stale privileges); Entra ID for production |
| Doc retrieval | PostgreSQL full-text search (`tsvector`, `websearch_to_tsquery`) over heading-chunked Markdown | — | Small corpus (~5 docs); no vector DB needed; deterministic and explainable | pgvector + Ollama embeddings (P2 upgrade) |
| Python env | **uv** (installed, 0.13.13) | — | Fast, lockfile, reproducible; fallback `py -3.12 -m venv` + pip | Poetry |
| Tests | Pytest (+ `httpx` AsyncClient), Playwright | — | — | — |
| Infra | Docker Compose: `db`, `api`, `web`; Ollama stays **on the host** | Compose v5.8.1 | Ollama native on Windows is already running; container→host access verified | Ollama container (CPU-only anyway; duplicates the 5 GB model) |

**Deviations from the proposed stack (for approval):**
1. **uv** instead of plain pip/venv: faster and reproducible, already installed.
2. **No n8n / Power Automate**: workflows are deterministic Python services. The PDF lists these as suggestions and allows alternatives.
3. **Full-text search instead of embeddings** for documents.
4. **Ollama runs on the host, not in Compose.**

Nothing else changes.

**Dev loop (Windows-native):** PostgreSQL in Docker. API (`uv run uvicorn --reload`) and web (`npm run dev`) run natively on Windows for fast reloads and direct `127.0.0.1:11434` Ollama access. `docker compose up` runs the full stack for reproducibility and the demo; there the API reaches Ollama via `http://host.docker.internal:11434`, which M0 verified from a container.

## 3. Repository layout (refined)

```text
poly-packaging-erp/
├── apps/web/                    # Next.js portal
├── services/api/
│   ├── app/
│   │   ├── core/                # config, db session, security, clock, errors, logging
│   │   ├── models/              # SQLAlchemy models
│   │   ├── schemas/             # Pydantic DTOs
│   │   ├── services/            # domain services (business rules live ONLY here)
│   │   ├── api/                 # FastAPI routers (thin)
│   │   ├── agents/              # LangGraph graph, prompts, tool wrappers
│   │   └── integrations/        # adapters: mailbox, documents, notifications, erp_gateway
│   ├── migrations/              # Alembic
│   ├── seed/                    # importer + synthetic/*.json + sample_emails/ + documents/
│   ├── tests/{unit,api,acceptance,agent_eval}/
│   └── pyproject.toml
├── docs/
├── scripts/                     # PowerShell + sh helpers (dev up, seed, reset)
├── requirements/                # ORIGINAL assessment files — git-ignored
├── docker-compose.yml
├── .env.example
└── README.md
```

The `.gitignore` must exclude `requirements/*.pdf`, `requirements/*.xlsx`, `.env*` (except `.env.example`), `*.db`, `node_modules`, `.venv`, model files, screenshots and `playwright-report`. **[Decision D4]** If the importer must run from a fresh clone, the workbook must be available. Options: commit the xlsx (it is synthetic, `.example` domains), or ship a CSV export. Recommendation: ask before committing assessment materials. Default to git-ignoring them and documenting "place the workbook in `requirements/`".

## 4. Data model

### 4.1 Entity-relationship overview

```mermaid
erDiagram
  DEPARTMENT ||--o{ EMPLOYEE : has
  DEPARTMENT ||--o| DEPARTMENT_APPROVER : "approver mapping"
  EMPLOYEE ||--o| USER_ACCOUNT : logs_in_as
  VENDOR ||--o{ RAW_MATERIAL : preferred_for
  CUSTOMER ||--o{ PRODUCT : primary_customer
  RAW_MATERIAL ||--o{ INVENTORY_BALANCE : stocked_as
  PRODUCT ||--o{ INVENTORY_BALANCE : stocked_as
  INVENTORY_BALANCE ||--o{ INVENTORY_MOVEMENT : ledger
  EMPLOYEE ||--o{ PURCHASE_REQUEST : requests
  VENDOR ||--o{ PURCHASE_REQUEST : supplies
  RAW_MATERIAL ||--o{ PURCHASE_REQUEST : for
  PURCHASE_REQUEST ||--|{ APPROVAL_STEP : routed_through
  EMPLOYEE ||--o{ APPROVAL_STEP : decides
  PURCHASE_REQUEST ||--o| PURCHASE_ORDER : "becomes (unique)"
  PURCHASE_ORDER ||--o{ GOODS_RECEIPT : received_by
  GOODS_RECEIPT ||--|| INVENTORY_MOVEMENT : posts
  CUSTOMER ||--o{ SALES_ORDER : places
  PRODUCT ||--o{ SALES_ORDER : ordered
  SALES_ORDER ||--o{ PRODUCTION_ORDER : fulfilled_by
  CUSTOMER ||--o{ CUSTOMER_INVOICE : "owes (synthetic)"
  SALES_ORDER ||--o{ CUSTOMER_INVOICE : billed
  DOCUMENT ||--|{ DOCUMENT_CHUNK : split_into
  EMPLOYEE ||--o{ NOTIFICATION : receives
```

Cross-cutting tables: `audit_events`, `idempotency_records`, `outbound_messages` (simulated Teams/email), `user_sessions`. (LangGraph checkpoint tables only if the optional PostgreSQL checkpointer is adopted.)

### 4.2 Key tables and constraints

| Table | Key columns | Constraints and notes |
|---|---|---|
| `employees` | `employee_id` PK (`EMP001`), `department_code`, `source_role`, `app_role`, `status` | `app_role` enum EMPLOYEE/MANAGER/FINANCE/ADMIN (+ future SENIOR_APPROVER) |
| `user_accounts` | `employee_id` PK/FK, `email` unique, `password_hash`, `is_active` | Argon2; synthetic dev credentials |
| `department_approvers` | `department_code` PK, `approver_employee_id` FK, `basis` text | Seeded: Procurement→EMP003 (source), others→EMP003 (`basis='fallback: PR-2026-003 precedent'`). Admin edits are audited |
| `vendors` | `vendor_id` PK, `status` CHECK in (Active, Inactive) | |
| `raw_materials` | `material_id` PK, `unit_cost_aed numeric(12,4)`, `reorder_level`, `preferred_vendor_id` FK | |
| `inventory_balances` | `inventory_id` PK, `item_type`, `material_id` FK NULL, `sku` FK NULL, `warehouse`, `on_hand_qty`, `target_stock_qty`, `warehouse_reorder_level` (source `Inventory.Reorder_Level`) | CHECK exactly one of material_id/sku, consistent with `item_type`; CHECK on_hand ≥ 0; **two partial unique indexes**: `(material_id, warehouse) WHERE material_id IS NOT NULL` and `(sku, warehouse) WHERE sku IS NOT NULL` (a nullable composite UNIQUE would let duplicates through, because NULLs never compare equal). *Implemented and verified in M1.* |
| `inventory_movements` | `movement_id`, `inventory_id`, `qty_delta`, `movement_type` (OPENING, RECEIPT, ADJUSTMENT), `reference_type/id`, `actor`, `created_at` | Append-only; balance updated in the same transaction |
| `purchase_requests` | `pr_id` PK, `requester_id`, `vendor_id`, `material_id`, `quantity` > 0, `unit`, `unit_cost_aed` snapshot, `total_value_aed`, `status`, `priority`, `notes`, `source_channel` (web/chat/email), `created_by_actor_type` (human/agent_on_behalf), `record_source`, `created_at` | Value computed server-side from the material master at submission; never accepted from the client or LLM |
| `approval_steps` | `step_id`, `pr_id`, `sequence`, `level` (DEPT_MANAGER/FINANCE_MANAGER/SENIOR_APPROVER), `approver_id` NULL, `status` (Waiting, Pending, Approved, Rejected, Cancelled, Blocked), `decided_at`, `comment`, `version` | UNIQUE(pr_id, sequence); CHECK approver ≠ requester (via service + trigger-free check in tx) |
| `purchase_orders` | `po_id` PK, `purchase_request_id` UNIQUE NULL, `vendor_id`, `material_id`, `quantity`, `quantity_received` NULL, `total_value_aed`, `status` (Open, Partially Received, Received, Cancelled), `expected_delivery`, `created_by`, `record_source` | CHECK (`record_source='source_workbook'` OR `purchase_request_id IS NOT NULL`) |
| `goods_receipts` | `receipt_id`, `po_id`, `quantity` > 0, `received_by`, `received_at`, `idempotency_key` | Service: qty ≤ outstanding under `FOR UPDATE` lock |
| `sales_orders`, `production_orders`, `customers`, `products` | as source | + `hold_review` fields on SO for BR07 |
| `customer_invoices` | `invoice_id`, `customer_id`, `so_id` NULL, `amount_aed`, `amount_paid_aed`, `issue_date`, `due_date`, `record_source='synthetic_supplement'` | Finance-restricted |
| `documents`, `document_chunks` | `doc_id`, `title`, `classification`, chunk `body`, `tsv tsvector` GIN index | Synthetic policies |
| `notifications` | recipient, type, payload, read_at | In-app (real) |
| `outbound_messages` | channel (TEAMS, EMAIL), recipient, payload, status (SIMULATED_SENT, FAILED), attempts | Simulated M365 delivery |
| `audit_events` | see §7.4 | Append-only for the runtime role: INSERT/SELECT grants only (database-enforced, verified in M1) |
| `idempotency_records` | (`user_id`, `idempotency_key`) PK, `endpoint`, `request_hash`, `state`, `response_status`, `response_body`, `created_at`, `expires_at` | 24 h retention |

## 5. Business processes

### 5.1 Procurement lifecycle (state machine)

```mermaid
stateDiagram-v2
  [*] --> Validating: submit (form / chat / email)
  Validating --> [*]: invalid / inactive vendor / duplicate → not created
  Validating --> PendingManager: created + routed
  PendingManager --> PendingFinance: approved & value > 25k
  PendingManager --> Approved: approved & value ≤ 25k
  PendingFinance --> PendingSenior: approved & value > 100k
  PendingFinance --> Approved: approved & value ≤ 100k
  PendingSenior --> Approved: approved
  PendingManager --> Rejected
  PendingFinance --> Rejected
  PendingSenior --> Rejected
  Validating --> ApprovalBlocked: any required stage has no eligible approver (e.g. > 100k, no senior approver)
  ApprovalBlocked --> Validating: admin "re-route" after fixing configuration (audited; re-resolves all approvers)
  ApprovalBlocked --> Cancelled: requester or admin cancels
  PendingManager --> Cancelled: requester withdraws
  Approved --> POCreated: same transaction
  POCreated --> [*]
  Cancelled --> [*]
```

**All approvers are resolved and snapshotted at submission.** If any required stage has no eligible approver, the PR is created directly in `Approval Blocked` (with a reason) and no stage is activated, so nobody spends effort approving a request that can never complete. Later configuration changes do **not** alter in-flight steps. Only an explicit, audited admin *re-route* re-resolves them, and re-route never decides anything.

PO lifecycle: `Open → Partially Received → Received` (or `Cancelled`). Inventory changes **only** on a goods receipt, never on approval.

**Create-PR pipeline (one DB transaction, `ProcurementService.submit`):**
1. Authorise: `pr:create`. The requester is always the authenticated user. Agent-submitted PRs are created **on behalf of** the session user, never for another employee.
2. Validate the payload (Pydantic): material and vendor exist, qty > 0, unit matches the material unit.
3. BR04: vendor Active, else `422 VENDOR_INACTIVE`.
4. Price: `total = qty × raw_materials.unit_cost_aed` (snapshot stored).
5. BR06 duplicate check (dataset I-2), else `409 DUPLICATE_SUSPECTED`.
6. Build the approval plan from the policy (BR01–03), resolve approvers, apply the self-approval exclusion.
7. Insert the PR + steps (first step `Pending`, the rest `Waiting`).
8. Write audit events + notification for the first approver + outbound Teams/email (simulated).
9. Commit; the response includes the PR id, value, approval chain and approver names.

### 5.2 Approval engine (deterministic)

- **Policy** (data, seeded from BR01–03):
  - `≤ 25,000 → [DEPT_MANAGER]`
  - `≤ 100,000 → [DEPT_MANAGER, FINANCE_MANAGER]`
  - `> 100,000 → [DEPT_MANAGER, FINANCE_MANAGER, SENIOR_APPROVER]`
  - Boundaries are exact: 25,000.00 → one step; 25,000.01 → two steps.
- **Resolution:**
  - DEPT_MANAGER → `department_approvers[requester.department]`, who must hold `app_role=MANAGER`
  - FINANCE_MANAGER → active employees with `app_role=FINANCE`
  - SENIOR_APPROVER → active holders of that role; none exist, so the step is `Blocked`
  - In every case the requester **and any ADMIN-role user** are excluded. If no candidate remains, the PR is `Approval Blocked` at submission, with an admin notification and an audit entry.
- **Admin hardening:**
  - admins cannot change their own role;
  - a `department_approvers` entry must reference a MANAGER;
  - role and mapping changes are audited and do not affect in-flight steps.

  This closes the route where an admin maps themselves in as an approver and then approves.
- **Sequential** stages, as the source data implies (PR-004: manager approved, then finance pending).
- **Decision endpoint** `POST /approvals/{step_id}/decision {decision, comment}`. Each check gives a fixed error:

  | Check | Error |
  |---|---|
  | Caller is a human session whose `employee_id == step.approver_id` (admins are not special) | `403` |
  | Step `status == Pending` and it is the current sequence | `409 STEP_NOT_PENDING` |
  | Optimistic concurrency `UPDATE … WHERE step_id=:id AND status='Pending'`; rowcount 0 | `409` |
  | `Idempotency-Key` honoured (same key → same response) | — |

  - On **reject**: PR `Rejected`, remaining steps `Cancelled`, requester notified.
  - On **approve**: the next step (approver already snapshotted) moves from `Waiting` to `Pending`, and its approver is re-validated as still active and eligible; if not, the PR becomes `Approval Blocked`. If it was the last step, the PR goes to `Approved` and the PO is created **in the same transaction** (`UNIQUE(purchase_request_id)` guarantees one PO). Then requester confirmation and audit.
- **Imported pending PRs** (PR-001, -002, -004) are fully actionable: their Approval_Log rows become steps.

### 5.3 Goods receipt
`POST /purchase-orders/{po_id}/receipts {quantity}` needs `receipt:create` (EMPLOYEE, MANAGER). The service:
1. locks the PO row (`FOR UPDATE`);
2. rejects if `quantity_received` is unknown (legacy PO-101) or qty > outstanding;
3. inserts the receipt + `RECEIPT` movement, increments the inventory balance (default warehouse from the existing balance row) and updates the PO status;
4. writes the audit event;
5. uses an idempotency key.

### 5.4 Sales order hold (BR07) — mandatory backend rule
`POST /sales-orders/{id}/release` is blocked (`409 CUSTOMER_ON_HOLD`) when the customer or SO is On Hold. Only FINANCE/MANAGER can record a hold review (with reason, audited) to release. **The rule and its authorisation are P0 (backend + automated tests, M3); only the dedicated hold-review screen may be simplified.** M1 provides the `hold_review_*` columns on `sales_orders` and the `so:hold_review` permission.

## 6. Agentic AI layer

### 6.1 Shape: one assistant, three capability groups

The [benchmark](environment-audit.md#7-local-llm-benchmark) shows `qwen3:8b` selected the right tool in 12/12 single-intent cases from a 7-tool set, but CPU inference is slow (~5–7 tok/s), so every extra LLM call costs seconds.

**Standardised M4 design (approved after the M0 review):**
- **One conversational assistant** with **one primary agent node**.
- **Three capability groups** (BI, Procurement, Operations) expressed as **role-filtered tool sets** (an EMPLOYEE never has finance tools bound).
- **A controlled tool executor** that injects the server-side user context, re-checks permissions and validates arguments.
- **Human confirmation interrupt** (`interrupt()`) before any proposed purchase request is submitted.
- **`InMemorySaver`** as the initial checkpointer.

**Optional improvements, not initial requirements:** a router in front of separate capability nodes (only if evaluation shows tool mis-selection) and a persistent PostgreSQL checkpointer. A multi-agent supervisor architecture will not be introduced without demonstrated need.

```mermaid
flowchart LR
  START((user msg)) --> A[agent node<br/>qwen3:8b + role-filtered tools<br/>BI · Procurement · Operations]
  A <--> T[(controlled tool executor<br/>server-side user ctx + RBAC<br/>Pydantic validation)]
  A --> C{{interrupt: confirm<br/>server-computed draft?}}
  C -- user confirms --> S[submit_purchase_request<br/>deterministic, re-validated, idempotent]
  C -- user cancels --> END((reply))
  S --> END
  A --> END
```

The diagram below shows the **optional** router variant only; the tool layer, security path and HITL interrupt are identical in both.

```mermaid
flowchart LR
  START((user msg)) --> R[router<br/>structured output:<br/>BI / PROCUREMENT / OPERATIONS / OUT_OF_SCOPE]
  R --> BI[BI node<br/>tools: 6 read]
  R --> PR[Procurement node<br/>tools: 6 read incl. draft]
  R --> OP[Operations node<br/>tools: 5 read]
  BI <--> T[(tool executor<br/>user ctx + RBAC)]
  PR <--> T
  OP <--> T
  PR --> C{{interrupt: confirm<br/>purchase request?}}
  C -- user confirms --> S[submit_purchase_request<br/>deterministic, idempotent]
  C -- user cancels --> END((reply))
  S --> END
  BI --> END
  OP --> END
```

- **Why not three independent agents or a supervisor/multi-agent swarm?** The three "agents" in the brief are capability groups behind one chat. One node (or a router + tool-scoped nodes) gives the same separation with one state object and one audit trail. Multi-agent hand-offs would add LLM calls and failure modes on a CPU-bound 8B model.
- **Write path:** the only write the agent can trigger is `submit_purchase_request`, and only after a LangGraph `interrupt()` returns an explicit user confirmation of the **server-computed draft**: value, approvers, stock, duplicate check. The LLM cannot fabricate that draft.
- **Checkpointer:** `InMemorySaver` initially (a pending confirmation is lost on API restart; the user simply asks again, and nothing is written before confirmation). `PostgresSaver` is an optional P2 upgrade for durability.
- **Email path:** `extract_purchase_request_from_email` is a **separate schema-constrained LLM call** (`format=<JSON schema>`, no tools). Ollama structured output and tools are unreliable in one request, so they stay separate. Its output feeds deterministic resolution (fuzzy match to `material_id`/`vendor_id`) and then the normal draft path. Missing or ambiguous fields produce a clarification question, never a guess.

### 6.2 Tool catalogue

All tools are thin wrappers over the **same domain services the REST API uses**. Each receives a `ToolContext(user_id, role, permissions, correlation_id, thread_id)` injected by the server. The LLM never supplies identity. Each tool re-checks permissions, validates input with Pydantic, returns compact JSON (ids, numbers, `as_of`, `source`), and is audited with `actor_type=agent_tool` and `on_behalf_of=user`.

| Tool | Group | R/W | Input | Output (key fields) | Permission | Service | Errors | Tests |
|---|---|---|---|---|---|---|---|---|
| `get_inventory_summary` | BI | R | `item_type?`, `query?` | items[{id,name,on_hand,unit,warehouse,reorder_level,status}], as_of | `inventory:read` | Inventory | NOT_FOUND | BI-01 |
| `get_low_stock_materials` | BI/Ops | R | — | below_reorder[], uncovered[], inbound_cover[] | `inventory:read` | Inventory | — | TS01 |
| `list_open_purchase_orders` | BI | R | `vendor_id?` | pos[{po_id,material,qty,received,status,expected_delivery,value}] + count of PRs awaiting approval (the user may mean either) | `po:read` | PO | — | BI-03 |
| `get_outstanding_receivables` | BI | R | `customer_id?` | customers[{id,name,outstanding_aed,overdue_aed,oldest_due}] | `finance:read` (FINANCE only) | Reporting | FORBIDDEN | TS06 |
| `get_sales_summary` | BI | R | `month?` (YYYY-MM, default current Asia/Dubai) | definition, total_aed, orders[], prior_month_total | `sales:read` | Reporting | INVALID_MONTH | BI-05 |
| `list_orders_requiring_attention` | BI/Ops | R | — | orders[{so_id,category,reason}] | `sales:read` | Reporting | — | TS05 |
| `find_material` | Proc | R | `query` | matches[{material_id,name,unit,unit_cost,preferred_vendor}] | `catalog:read` | Catalog | NO_MATCH/AMBIGUOUS | PA-03 |
| `get_vendor` | Proc | R | `query` | vendor{id,name,status,category,lead_time} or matches[] | `catalog:read` | Catalog | NOT_FOUND | PA-02 |
| `check_material_availability` | Proc | R | `material_id` | on_hand, reorder_level, inbound_po_qty, below_reorder | `inventory:read` | Inventory | NOT_FOUND | PA-03 |
| `extract_purchase_request_from_email` | Proc | R (LLM) | `email_id` | {material_text, quantity, unit, vendor_text, priority, needed_by, missing[], injection_flag} + resolved ids | `pr:create` | Mailbox + Extraction | EMAIL_NOT_FOUND | PA-04, SEC-07 |
| `draft_purchase_request` | Proc | R | `material` (id **or** name), `vendor?` (id or name), `use_preferred_vendor: bool` (explicit; a vague "approved supplier" → clarification question, not a default), `quantity`, `unit`, `justification?` | draft{draft_token, resolved material_id/vendor_id, value_aed, approval_chain[{level,approver}], vendor_status, availability, duplicate_of?, blocking_errors[]} | `pr:create` | Procurement (dry-run; **server-side ID resolution**, because the benchmark showed the model passes names as IDs) | NO_MATCH/AMBIGUOUS (+candidates), VENDOR_INACTIVE, DUPLICATE_SUSPECTED, NO_APPROVER | TS02-04 |
| `submit_purchase_request` | Proc | **W** | `draft_token` (server-signed draft id; LLM cannot alter fields) | pr_id, status, approvers | `pr:create` + **user confirmation (interrupt)** | Procurement | as draft; IDEMPOTENT_REPLAY | PA-01, E2E |
| `get_purchase_request_status` | Proc/Ops | R | `pr_id` | status, steps[] | own PR, or approver/FINANCE/ADMIN | Procurement | FORBIDDEN | — |
| `get_order_status` | Ops | R | `order_id` (SO/PO/PR/MO by prefix) | status + linked records | role-scoped; **PR ids delegate to the same row-scoping as `get_purchase_request_status`** (no IDOR) | Orders | NOT_FOUND (also returned for out-of-scope PRs) | OA-02 |
| `get_production_orders` | Ops | R | `status?` | mos[] | `production:read` | Production | — | OA-01 |
| `get_inventory_shortages` | Ops | R | — | rm_shortages[], fg_shortfalls[{sku, ordered, on_hand, gap, so_ids}] | `inventory:read` | Inventory | — | OA-03 |
| `summarise_pending_tasks` | Ops | R | — | tasks[] derived for the caller's role (approvals awaiting me, POs to receive, blocked SOs, MOs due) | authenticated | Tasks (derived) | — | OA-04 |
| `search_company_documents` | Ops | R | `query`, `limit≤5` | chunks[{doc,title,heading,snippet,classification}] | `docs:read` + classification filter | Documents (FTS) | — | OA-05 |

**Deliberately absent:**
- approve/reject;
- any SQL or "run query" tool;
- shell/file tools;
- update/delete of master data;
- user/role administration;
- anything accepting `user_id` or `employee_id` as an identity parameter.

### 6.3 Deterministic vs agentic responsibilities

| AI (probabilistic) | Deterministic code (authoritative) |
|---|---|
| Understanding the request; choosing tools and arguments | Authentication, permissions, row scoping |
| Extracting fields from free-text email | Matching extracted text to master-data IDs; unit checks |
| Asking clarifying questions | Price/value calculation; approval routing; thresholds |
| Summarising tool results in plain language | Duplicate detection, idempotency, uniqueness |
| — | State transitions, PO creation, inventory postings, audit |

Grounding controls:
- Tools return **pre-computed flags and categories** (`below_reorder`, `shortfall`, `category`), because the benchmark showed the 8B model mis-compares numbers ("850 is above 3000").
- **Deterministic results are authoritative.** For structured business facts (quantities, amounts, statuses, reorder classifications, approval chains) the chat UI renders the **trusted tool output directly** (tables/cards) beside the model's summary, rather than relying only on free-form model text.
- The system prompt instructs the model to use only figures from tool output, and tools return explicit `as_of` and `source`. The eval harness checks that numbers in an answer appear in that turn's tool outputs. **Prompt instructions reduce but do not eliminate hallucination or prompt injection**; the controls that actually bound the impact are server-side (no approval tool, server-signed drafts, re-validation on submit, RBAC on every tool).
- The M0 benchmark demonstrates **feasibility, not production-level reliability**; the observed failure modes are retained in [risks-and-assumptions.md](risks-and-assumptions.md) (R2, R14–R16).
- When the LLM is unavailable, the API returns `503 ASSISTANT_UNAVAILABLE`, and the portal's deterministic screens and forms keep working.

## 7. Security and reliability

### 7.1 Roles and permissions (server-enforced)

| Permission | EMPLOYEE | MANAGER | FINANCE | ADMIN |
|---|:-:|:-:|:-:|:-:|
| catalog/inventory/PO/SO/production read | ✓ | ✓ | ✓ | ✓ |
| `pr:create` (as self) | ✓ | ✓ | ✓ | — *(proposed: admins administer, they don't buy)* |
| PR read | own | own + assigned + dept | all | all |
| approval decision | ✗ (cannot be an approver) | only if the snapshotted assigned approver | only if the snapshotted assigned approver | ✗ never (excluded from resolution) |
| `receipt:create` | Procurement/Production dept only | Procurement/Production dept only | — | — |
| `finance:read` (receivables) | ✗ (TS06) | ✗ | ✓ | ✗ (least privilege; system admins manage users, not finance data) |
| `sales:read` summary | ✓ | ✓ | ✓ | ✓ |
| SO hold release review | — | ✓ | ✓ | — |
| user/department-approver admin | — | — | — | ✓ (audited; cannot approve) |
| audit log read | own actions | dept | all | all |

Enforcement happens in one FastAPI dependency (`require(permission)`) + service-level row scoping. The **same functions** run for REST and agent tools. The UI hides what you can't do, but that is cosmetic only.

### 7.2 Financial and procurement controls
- The server computes values.
- The vendor must be active.
- BR06 duplicate check.
- Sequential approvals.
- Assigned approver only, with self-approval excluded at resolution and re-checked at decision.
- Admins cannot bypass.
- PO uniqueness per PR (DB constraint).
- PO only in the final-approval transaction.
- Receipt ≤ outstanding.
- No negative stock.

### 7.3 Transaction integrity and idempotency
- **One transaction per business command**: PR + steps + audit + notification rows commit together. Outbound delivery (simulated Teams/email) is an **outbox** row processed after commit, so a delivery failure never rolls back the business change. It is retried with backoff and marked `FAILED` after N attempts.
- **Request idempotency** (network retries): `Idempotency-Key` header on all POST commands, with keys stored per user and request hash. A replay returns the stored response. The same key with a different body returns `422`. Agent tools derive the key from `(thread_id, tool_call_id)`.
- **Business duplicate detection** (BR06): a different concern. Two *distinct* submissions with identical content return `409` for human review.
- **Concurrency:**
  - Approvals use conditional updates (status guard).
  - Receipts use `SELECT … FOR UPDATE`.
  - `UNIQUE(purchase_request_id)` on POs is the final backstop against double-approval races.
  - PR/PO number generation uses a Postgres sequence formatted `PR-2026-NNN`, with no gaps from collisions.

### 7.4 Audit events
`audit_events(event_id uuid, occurred_at timestamptz, actor_employee_id, actor_type {human, agent_tool, system}, on_behalf_of_employee_id, action, entity_type, entity_id, outcome {success, denied, failed}, correlation_id, details jsonb)`

- It covers logins (success/failure), PR create/validation failures, approval decisions, PO creation, receipts, denied permission checks, agent tool calls (name, args summary, outcome) and admin changes.
- Never stored: passwords, tokens, raw email bodies (store email id + hash) or full LLM prompts.
- **Database-enforced (implemented and verified in M1):** the API connects as a separate least-privilege runtime role (`pp_app`), not as the schema owner. It holds only INSERT/SELECT on `audit_events`, `inventory_movements` and `goods_receipts`, and has no TRUNCATE or DDL rights anywhere; tests confirm that UPDATE/DELETE/TRUNCATE are refused. Migrations, the importer and the destructive demo reset run as the owner role (`pp_owner`).
- **Application-level (not database-enforced):** *what* gets audited, and that no API endpoint exposes audit mutation. The owner role (and a database superuser) can still alter audit rows; production would add write-once log shipping.

### 7.5 Agent security
- **Identity from session:** user context comes from the authenticated session, never from the prompt.
- **Tools:** tool allow-list per role (for example, finance tools are not even bound for EMPLOYEE), plus re-checks inside each tool.
- **Untrusted content:** email and document text is wrapped in delimiters labelled untrusted. Extraction is schema-only, and its `injection_flag` is surfaced to the user.
- **Writes:** writes only via a confirmed, server-signed draft.
- **Limits:** a max tool-call budget per turn (e.g. 6) and request timeouts.
- **Outputs:** tool outputs are truncated and redacted per classification.

### 7.6 Failure handling

| Failure | Handling |
|---|---|
| Ollama down / slow | Health check; 60–120 s timeout; one retry for read-only turns; `503` with friendly UI message; portal still works |
| Invalid tool args from LLM | Pydantic error returned to the model as a tool error (max 2 repairs), then a clarification question to the user |
| Malformed structured output | Re-ask once with the validation error; then report extraction failure |
| DB error mid-command | Transaction rollback; error id in the response; audit `failed` (separate tx) |
| Missing approver | `Approval Blocked` state + admin notification |
| Notification delivery failure | Outbox retry with backoff; `FAILED` status visible; business data unaffected |
| Duplicate client retry | Idempotency replay |

### 7.7 Security refinements (M0 review)

| Concern | Control | Where / status |
|---|---|---|
| Active account and employee checks | Every request re-reads `user_accounts.is_active` and `employees.status`; failing either revokes the session | M1 — implemented and verified |
| Secure session handling | Opaque 256-bit token, SHA-256 digest stored, httpOnly + SameSite=Lax (+ Secure behind HTTPS), 8 h absolute / 2 h idle expiry, revocation on logout, lockout after 5 failed logins | M1 — implemented and verified |
| CSRF for cookie-authenticated state changes | Synchronizer token (digest in the session row) required in `X-CSRF-Token` on every authenticated POST/PUT/PATCH/DELETE; Origin / `Sec-Fetch-Site` guard on all state-changing requests including login | M1 — implemented and verified |
| Stale privileges after role change / revocation | No role claims in tokens; role and permissions resolved from the database per request | M1 — implemented and verified |
| Administrator self-escalation | ADMIN has no `pr:create`, `approval:decide`, `so:hold_review`, `finance:read` or (M2) `commercial:read`; admin endpoints (M3) will refuse changes to the caller's own role and approver mappings that point at the caller or at a non-MANAGER | Permission map M1 — verified; endpoint guards M3 — planned |
| Approver eligibility at decision time | Decision re-checks that the caller is the snapshotted approver **and is still active and still holds an approving role**; otherwise `403` and the PR moves to `Approval Blocked` for re-routing | M3 — planned |
| Approver role changes / revocation | In-flight steps are not silently reassigned; revalidation at decision time (above) plus an audited admin re-route | M3 — planned |
| Cross-user resource access | Row scoping in services (own PRs, assigned approvals, department); non-visible resources return `404`, not `403`, to avoid enumeration | Read side M2 — implemented and verified (PR scope, audited 404); write side M3 — planned |
| Concurrent duplicate requests | Partial unique index on open requests `(requester, vendor, material, quantity)` as a DB backstop, plus a transaction-scoped advisory lock around the BR06 24-hour check | Index M1 — verified; service lock M3 — planned |
| Agent conversation and draft ownership | Threads and draft tokens are bound to the creating user and session; another user's token or thread id is rejected | M4 — planned |
| Server-side draft confirmation | `submit_purchase_request` accepts only a server-issued draft token after the interrupt is confirmed by the same user | M4 — planned |
| Re-validation on submit | Vendor status, price, BR06 duplicate rule and approval routing are recomputed at submission; a changed draft is rejected and re-presented | M3/M4 — planned |
| LLM authority | The model never determines identity, role, permission or approval outcome; tools receive the server-side user context | M4 — planned (design rule) |

## 8. As built in M2 (read side)

```text
Browser ── Next.js server components (apiGet, caller's cookie, no-store) ── /api/* ──┐
                                                                                      v
FastAPI routes/business.py (thin: parse params, pass AuthContext + business date)
   └─> services: catalog · inventory · procurement · sales · finance · reports
          ├─ access.require(permission)  -> 403 + audit event
          ├─ procurement.pr_scope_clause -> out of scope = 404 + audit event
          └─ access.commercial(...)       -> value fields null + restricted_fields
   └─> PostgreSQL (runtime role pp_app; read-only queries in M2)
```

- **Authorisation:** the service, not the route, owns the permission check, so M4 agent tools that call the same functions with the end user's `AuthContext` get identical enforcement (see the tool mapping in the M2 report §11).
- **Time:** business logic uses the injectable clock's `business_today` (Asia/Dubai), which tests pin and advance.
- **Reports:** reports are deterministic functions over current rows. Derived tasks are not stored.
- **Responses:** `/api/*` responses carry `Cache-Control: no-store` and `Vary: Cookie`.
- **Frontend:** protected pages are partial-prerendered with a data-free static shell; all business data is fetched per request inside `<Suspense>`.
- **Types:** frontend API types are generated from OpenAPI and checked by a test.

## 9. As built in M3 (write side)

```text
Browser client components (CSRF + Idempotency-Key) ── /api/* ──> routes/workflow.py (thin)
   └─> services: purchasing · approvals · receiving · holds · notifications · audit_view
          └─ commands.run_command: authorise -> replay check -> one transaction
                 idempotency record + state change + audit + notifications + simulated outbox
   └─> PostgreSQL: row locks, advisory lock (BR06), unique constraints,
                   hold-revision triggers, append-only grants
```

Where the build differs from §5 and §7 above (this section is authoritative):
- Reusing an idempotency key with a different body returns `409 IDEMPOTENCY_KEY_REUSED`, not `422`.
- Concurrency uses row locks plus a request version, rather than conditional updates alone.
- Email and Teams outbox rows are written as `SIMULATED_SENT`. There is **no delivery worker,
  retry or `FAILED` state**; those belong to a real integration.
- Sequence numbers may have gaps after rolled-back transactions.
- The agent items in §6 were design-only in M3 and are now implemented as built in §10 below.

## 10. As built in M4 (agentic AI assistant)

```text
Browser (/assistant, CSRF cookie) ── /api/assistant/* ──> routes/assistant.py (thin)
   └─> agents/service.py (conversation ownership, rec.lock -> draft.lock, role-change hygiene)
          └─> LangGraph StateGraph (InMemorySaver checkpointer; ContextVar runtime isolation)
                 ├─ agent node (ChatOllama qwen3:8b + role-filtered schemas from 18-tool registry)
                 ├─ tools node (controlled execute_tool: agent_context, RBAC re-check, Pydantic,
                 │              loop guard, max 6 tool calls / 12 graph steps, audit events)
                 │    ├─ BI (6 read tools)           -> inventory, procurement, finance, sales
                 │    ├─ Procurement (6 read/draft)  -> purchasing.resolve/preview, mailbox, extraction
                 │    └─ Operations (6 read tools)   -> sales, procurement, reports, documents (FTS)
                 ├─ confirm_draft node (LangGraph interrupt() pause; zero DB commit)
                 │    └─ resumed ONLY via POST /api/assistant/conversations/{id}/confirm or /cancel
                 ├─ submit_draft node (deterministic purchasing.submit + draft-{draft_id} idempotency)
                 └─ grounding_guard node (contradiction & numeric check + deterministic summary)
```

Where the M4 build refines or differs from §6 above (this section is authoritative):
- **Single agent node + 18 typed read/preview tools** across the three logical capability groups (`business_intelligence`, `procurement`, `operations`). No separate LLM router call was added; live `qwen3:8b` evaluation achieved 100% tool selection accuracy without one.
- **No `submit_purchase_request` LLM tool:** submission is never callable by the model. `draft_purchase_request` runs `purchasing.preview`, stages a server-generated `PendingDraft` (bound to `user_id`, `employee_id`, `conversation_id`, `draft_id`, 15-minute TTL, canonical `PurchaseRequestInput`, and SHA-256 `fingerprint`), and routes into `confirm_draft` (`interrupt()`). Only an authenticated human `POST .../confirm` request revalidates permissions, freshness, and active interrupt state before resuming LangGraph into the deterministic `submit_draft` node.
- **Non-serializable runtime isolation:** `Session`, `AuthContext`, and `Settings` are passed via `contextvars.ContextVar` outside LangGraph state so credentials and DB handles never enter `InMemorySaver` checkpoints.
- **Role-change and logout hygiene:** `AssistantStore` tracks `last_role` and tags stored messages with their live `required_permissions`. Role downgrades redact prior restricted messages and drop the checkpoint; logout and account deactivation purge all in-memory conversations and checkpoints for the user.
- **Section 19 CPU latency & reliability optimisation:** Once Ollama selects a self-contained read tool (`TERMINAL_READ_TOOLS`) or read-only availability/vendor lookup, the graph transitions directly to `grounding_guard` and formats the authoritative tool payload deterministically, eliminating a second 60–90 s CPU summary call and preventing 8B numerical comparison errors. When model prose is generated, `verify_and_ground_response` checks for prohibited-action claims, premature submission claims, fabricated IDs, numerical contradictions, and currency mismatches.
- **Honest integration boundaries:** Ollama (`qwen3:8b`), LangGraph, FastAPI, Next.js, and PostgreSQL are implemented and functional. Outlook is **Local sample mailbox — Outlook simulation.** (`seed/sample_emails/`). SharePoint is **Local policy library — SharePoint simulation.** (`documents` / `document_chunks` PostgreSQL FTS). Teams & Email notifications remain simulated outbox rows. Dynamics 365 / Dataverse / Graph / Entra ID remain architecture-only.
- **Known prototype limitation:** `InMemorySaver` and `AssistantStore` are volatile in-process memory (bounded to 200 global conversations, 20 per user, 60 messages per conversation). Pending drafts do not survive an API restart (confirm returns `409 CONVERSATION_STATE_LOST`), whereas already-committed purchase requests are durable in PostgreSQL and recover safely via `IdempotencyRecord`. See [docs/m4-implementation-report.md](m4-implementation-report.md), [docs/agent-tools.md](agent-tools.md), and [docs/agent-evaluation.md](agent-evaluation.md).
