# Poly Packaging ERP — prototype with an agentic AI layer

A PostgreSQL-backed ERP prototype for Poly Packaging (the fallback the assessment allows when no
Dynamics 365 environment is available), with a FastAPI backend, a Next.js portal, and a governed
local-LLM assistant (LangGraph + Ollama `qwen3:8b`).

> **Status: M5 complete; M5.5 owner personal acceptance passed (GO for M6 submission preparation;
> see [docs/m55-owner-acceptance-report.md](docs/m55-owner-acceptance-report.md)).** M5 (integration and hardening): On top of the schema, importer, authentication
> (M1), role-scoped reads and reports (M2), transactional procurement/approval/receipt/hold
> workflows (M3) and the governed **AI Assistant** (`/assistant`, M4: LangGraph `StateGraph`,
> `InMemorySaver`, `interrupt()`, local Ollama `qwen3:8b`, 18 role-filtered typed tools in three
> capability groups), M5 adds durable goods-receipt deduplication, transaction-level protection of
> the financial terms a person confirms on an assistant draft, explicit Microsoft integration
> boundaries, and the official TS01–TS08 acceptance suite. Purchase requests proposed from chat or
> the local sample mailbox require explicit human confirmation; financial approvals, PO creation,
> goods receipts and hold releases remain strictly human-only in the ERP portal.
>
> **Integration status disclosure:** PostgreSQL ERP, FastAPI, Next.js, LangGraph orchestration, and
> local Ollama `qwen3:8b` are implemented and functional. Outlook is **Local sample mailbox — Outlook
> simulation.** (`seed/sample_emails/`). SharePoint is **Local policy library — SharePoint
> simulation.** (PostgreSQL full-text search over `seed/documents/`). Email and Teams notifications
> are **simulated** outbox rows. Power Automate is represented by deterministic Python workflow
> services. Dynamics 365, Dataverse, Microsoft Graph, and Entra ID remain architecture-only.
>
> See [docs/m5-implementation-report.md](docs/m5-implementation-report.md),
> [docs/user-acceptance-checklist.md](docs/user-acceptance-checklist.md),
> [docs/m4-implementation-report.md](docs/m4-implementation-report.md),
> [docs/agent-tools.md](docs/agent-tools.md), [docs/agent-evaluation.md](docs/agent-evaluation.md),
> [docs/m3-implementation-report.md](docs/m3-implementation-report.md),
> [docs/m2-implementation-report.md](docs/m2-implementation-report.md), and
> [docs/m1-implementation-report.md](docs/m1-implementation-report.md).

| Component | Technology | Runs |
|---|---|---|
| Database | PostgreSQL 16.16 | Docker (`127.0.0.1:5433`) |
| API | Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, LangGraph, uv | Native Windows (dev) or Docker |
| Web | Next.js 16.5 (App Router), React 19, TypeScript, Tailwind CSS 4 | Native Windows (dev) or Docker |
| LLM | Ollama `qwen3:8b` (`langchain-ollama`) | Windows host only (`127.0.0.1:11434`), never in Compose |

## 1. Prerequisites

- Windows 10/11 with **Docker Desktop** (Compose v2), **Python 3.12**, **uv**, **Node.js ≥ 20.9** (tested
  on 26.14) and **Git**. All commands below are **Windows PowerShell 5.1** compatible (no `&&`).
- Optional for M4+: **Ollama** with `qwen3:8b` installed on the host.

## 2. Place the original workbook

The assessment files are not in Git. Copy them into `requirements/`:

```powershell
# requirements\Poly_Packaging_Sample_Dataset.xlsx   (required by the importer)
# requirements\Khalid_test.pdf                      (reference only)
.\scripts\verify-source-files.ps1    # checks presence and SHA-256
```

## 3. Configure the environment

```powershell
Copy-Item .env.example .env
notepad .env   # change every password; keep the URLs in step with them
```

`DEMO_USER_PASSWORD` is **required** and deliberately empty in `.env.example`: choose your own
development-only password (at least 12 characters; a generator command is in `.env.example`). The seed
refuses empty, short or placeholder values. The database role passwords are read by PostgreSQL only
when its data volume is first created.

## 4. Start PostgreSQL

```powershell
docker compose up -d db
docker compose ps          # wait for "healthy"
```

The first start runs `infra/postgres/init/01-roles-and-databases.sh`, which creates:
`pp_owner` (owns the schema, runs migrations/seed), `pp_app` (least-privilege runtime role used by the
API), the `poly_erp` database and the isolated `poly_erp_test` database used by the tests.

## 5. Backend dependencies

```powershell
Set-Location services\api
uv sync --frozen
```

## 6. Frontend dependencies

```powershell
Set-Location ..\..\apps\web
npm ci
Set-Location ..\..
```

## 7. Database migrations

```powershell
Set-Location services\api
uv run alembic upgrade head    # 0001 schema and grants, 0002 indexes and hardening, 0003 hold revisions,
                               # 0004 durable goods-receipt operation key (additive, keeps data)
```

## 8 & 9. Import the workbook and the synthetic supplements

```powershell
uv run python -m seed all              # workbook import + synthetic supplements, one transaction
# or separately:
uv run python -m seed import-workbook  # original workbook only
uv run python -m seed synthetic        # labelled supplements + demo logins
```

The importer validates the workbook (structure, required values, enumerations, relationships,
arithmetic) and **writes nothing** if anything is wrong. It is **idempotent**: rerunning inserts only
missing rows and never modifies existing ones. Rows that differ from the source (e.g. a request
approved in the app) are reported as preserved. Every row carries `record_source`:
`source_workbook`, `derived_from_source`, `synthetic_supplement` or `application`.

Changed `DEMO_USER_PASSWORD` after seeding? The seed never overwrites existing accounts, so rotate
them explicitly (development only; this also revokes their sessions):

```powershell
uv run python -m seed rotate-demo-passwords
```

**Destructive demo reset** (explicit opt-in; refuses `APP_ENV=production`):

```powershell
uv run python -m seed reset --confirm-destroy poly_erp
```

## 10. Start the backend

```powershell
# in services\api
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
# health:    http://127.0.0.1:8000/api/health   readiness: /api/health/ready   docs: /api/docs
```

## 11. Start the frontend

```powershell
# in a second terminal, in apps\web
npm run dev
# open http://localhost:3000
```

The browser only talks to `http://localhost:3000`; Next.js forwards `/api/*` to the API
(`API_INTERNAL_URL`, default `http://127.0.0.1:8000`), so cookies stay first-party.

## 12. Demo authentication

Sign in with an employee email and `DEMO_USER_PASSWORD` from your `.env`:

| Email | Employee | Department | Workbook role | App role |
|---|---|---|---|---|
| ravi@polypack.example | EMP001 Ravi Menon | Production | Employee | EMPLOYEE |
| nadia@polypack.example | EMP002 Nadia Farooq | Procurement | Employee | EMPLOYEE |
| karan@polypack.example | EMP003 Karan Shah | Procurement | Department Manager | MANAGER |
| laila@polypack.example | EMP004 Laila Ahmed | Finance | Finance Manager | FINANCE |
| imran@polypack.example | EMP005 Imran Qureshi | IT | Administrator | ADMIN |
| meera@polypack.example | EMP006 Meera Das | Sales | Employee | EMPLOYEE |

These accounts are synthetic and development-only. Passwords are stored as Argon2id hashes. Five
failed attempts lock an account for 15 minutes. Sessions expire after 8 hours, or after 2 hours idle.

## 13. Run the tests

Commands below start from the **repository root**.

```powershell
# backend (uses ONLY the poly_erp_test database; the suite refuses any other target)
Set-Location services\api
uv run pytest
uv run ruff check .

# frontend
Set-Location ..\..\apps\web
npm run lint
npm run typecheck
npm run build

# HTTP smoke tests (API + web must be running; see 10 and 11, or `npm run start` after
# `npm run build`). These request server-rendered HTML; they are NOT browser tests.
npm run smoke              # M1: login, session, health (22 checks)
npm run smoke:business     # M2: every business page per role, restrictions, filters (102 checks)

# real-browser walkthrough: drives headless Chrome over the DevTools protocol (no extra
# dependencies): login form, client navigation, sign-out + back button, user switch, 4 roles.
# Set BROWSER if Chrome is elsewhere (Edge works too); SHOTS=<folder> keeps the screenshots.
npm run browser

# Browser scripts against the dev server must use http://localhost:<port> (the Next.js dev
# server serves its client assets only to localhost, so 127.0.0.1 pages never hydrate).
# M3 write workflows in a real browser. IT CHANGES DATA: only against a disposable, freshly
# seeded instance (for example an API pointed at poly_erp_test), never the demonstration data.
# $env:WEB_URL="http://localhost:3001"; $env:WORKFLOWS_ON_DISPOSABLE_DATA="yes"
npm run browser:workflows

# M4 AI assistant real-browser walkthrough (live Ollama qwen3:8b + disposable test DB):
# $env:WEB_URL="http://localhost:3001"; $env:WORKFLOWS_ON_DISPOSABLE_DATA="yes"
node scripts/browser-assistant.mjs

# M4 live local-model evaluation harness (27 scenarios + 17-step E2E on isolated poly_erp_test):
Set-Location ..\..\services\api
uv run python tests/agent_eval/eval_ollama.py

# API contract: regenerate the frontend types after changing a backend schema
# (tests/test_m2_contract.py fails while they are out of date)
uv run python scripts/export_ts_types.py
```

## Business workflows (M3)

| Step | Who (demo account) | Where |
|---|---|---|
| Raise a request (preview, then submit) | any business role, e.g. ravi | Purchase requests, New |
| Approve or reject | the assigned approver (karan, then laila above AED 25,000) | Approvals |
| Receive goods (partial or full) | Procurement staff (nadia, karan) | the purchase order |
| Review, then release a hold | karan or laila | the sales order |
| Notifications / audit trail | everyone / laila, imran | sidebar |

Settings: `RECEIVING_DEPARTMENTS` (default `PROCUREMENT`) and `IDEMPOTENCY_TTL_HOURS` (default 168).

## Governed AI Assistant (M4)

- Open `/assistant` after signing in (requires Ollama running locally on `127.0.0.1:11434` with `qwen3:8b`).
- Capabilities are role-filtered across **Business Intelligence** (6 read tools), **Procurement** (6 read/preview/extraction tools), and **Operations** (6 read/policy tools).
- Sample procurement emails (`SYN-MAIL-001`..`SYN-MAIL-004`) are read from the allowlisted local folder (`Local sample mailbox — Outlook simulation.`).
- Company policies (`POL-*`) are searched via PostgreSQL full-text search (`Local policy library — SharePoint simulation.`).
- Proposed purchase requests pause in LangGraph `interrupt()` and display a server-calculated confirmation card; nothing is written to PostgreSQL until the authenticated user explicitly clicks **Confirm & Submit**.
- If Ollama is offline or times out, the assistant returns a clean 503/504 message while all ERP portal workflows remain fully operational.

## 14. Stop local services safely

```powershell
# native mode: stop the API and web servers with Ctrl+C in their terminals, then:
docker compose --profile app stop   # stops every project container (db, and api/web if running); keeps data
# docker compose --profile app down     # removes containers, KEEPS the database volume
# docker compose --profile app down -v  # DESTROYS the project's database volume (poly-erp_pgdata) - never for the demo
```

Pass `--profile app` when stopping: the `api` and `web` services belong to that profile, and
commands without it do not address them.

## Full Docker Compose alternative

Runs PostgreSQL, the API and the web app in containers (Ollama stays on the host and is reached via
`host.docker.internal`). **The `--profile app` flag is required**: a plain
`docker compose up -d --build` starts only PostgreSQL, because `api` and `web` are in the `app` profile.

```powershell
# stop the native API/web first: the containers publish the same ports 8000 and 3000
docker compose --profile app up -d --build
docker compose --profile app ps                                   # db healthy, api and web Up
docker compose --profile app run --rm api python -m seed all      # first run only; idempotent
# open http://localhost:3000
docker compose --profile app stop
```

The native and Docker modes share the same database volume (`poly-erp_pgdata`), so data created in
one is visible in the other. The API container runs `alembic upgrade head` as `pp_owner` on start,
then serves as `pp_app`. The API refuses to start if `DATABASE_URL` uses a role that could modify the
append-only tables (for example the owner role). With `APP_ENV=production`, `/api/docs` is disabled
and readiness returns no internal details. All published ports are bound to `127.0.0.1`.

## Isolated rehearsal (practise workflows without touching the demo data)

Write workflows (approvals, receipts, confirmed assistant drafts) change data permanently. Rehearse
them on the disposable `poly_erp_test` database with a second API/web pair on ports 8001/3001.
Stop the native API/web (8000/3000) first; PostgreSQL stays running.

```powershell
# Terminal 1 - repository root: rehearsal API on 8001 against poly_erp_test
. .\scripts\use-rehearsal-db.ps1          # refuses anything but poly_erp_test
Set-Location services\api
uv run alembic upgrade head
uv run python -m seed reset --confirm-destroy poly_erp_test   # fresh copy of the source data
uv run uvicorn app.main:app --host 127.0.0.1 --port 8001

# Terminal 2 - repository root: rehearsal web on 3001, proxying to 8001
. .\scripts\use-rehearsal-db.ps1
Set-Location apps\web
npm run dev -- --port 3001
# open http://localhost:3001 (the same demo accounts and password)
```

Re-run the `seed reset` line to start the rehearsal over. Stop both with Ctrl+C. Do not run
`uv run pytest` during a rehearsal: the test suite also uses and wipes `poly_erp_test`.

## Repository layout

```text
apps/web/                  Next.js portal (login, shell, M2/M3 business pages, M4 /assistant workspace)
services/api/app/core/     config, db session, clock, errors, logging, middleware, security, permissions
services/api/app/models/   SQLAlchemy models (25 tables)
services/api/app/schemas/  request/response models (including assistant schemas)
services/api/app/services/ business services: auth, audit, access, catalog, inventory, procurement,
                           sales, finance, reports, documents, purchasing, approvals, receiving, holds
services/api/app/agents/   M4 LangGraph workflow, 18-tool registry, drafts store, extraction, grounding
services/api/app/api/      FastAPI routes (thin; business, workflow, and assistant routes)
services/api/app/integrations/  adapters (Ollama probe, local sample mailbox simulation,
                           Microsoft boundary: interfaces + NotConfigured production stubs)
services/api/migrations/   Alembic migrations (hand-reviewed)
services/api/seed/         workbook importer, synthetic supplements, policy docs, sample emails
services/api/tests/        pytest suite (real PostgreSQL)
infra/postgres/init/       first-run role and database creation
scripts/                   PowerShell helpers
docs/                      design, decisions, reports
requirements/              original assessment files (NOT in Git)
```

## Key assumptions

- Business time zone **Asia/Dubai**. Date-only source values stay dates; timestamps are stored as UTC
  `timestamptz`.
- BR05 uses the material-level reorder level (decision D1, an approved prototype assumption).
- BR06 also treats an identical **open** request as a duplicate (approved prototype extension).
- Departments without a manager route to the Procurement manager (explicit `department_approvers`
  configuration). **No senior approver exists**: requests above AED 100,000 will enter a safe
  blocked state.
- Monthly "sales" means **order intake** by order date (not invoiced revenue); on-hold value is
  reported separately.
- Administrators see no commercial values or receivables (separation of duties, decision D5).
- Receivables, policy documents, sample emails and demo logins are **synthetic** supplements.

See [docs/](docs/) for the architecture, dataset analysis, decisions and risks.
