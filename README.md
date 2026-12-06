# Poly Packaging ERP — prototype with a governed agentic AI layer

A working ERP prototype for a packaging manufacturer, with a conversational assistant that can read
business data, extract purchase requests from emails and **propose** purchases, but cannot approve
anything. Built for the *Dynamics 365 & Agentic AI Engineer* assessment under a zero-cost constraint.

> **Read first.** Dynamics 365 / Dataverse was not available in the author's tenant, so, as the brief
> explicitly allows, the ERP is implemented in **PostgreSQL + FastAPI**. Integration status is stated
> plainly in [Microsoft integration status](#microsoft-integration-status): nothing Microsoft is live.

> **The full application cannot be run from this repository alone.** The database is initialised from the
> assessment's sample workbook (`Poly_Packaging_Sample_Dataset.xlsx`), which is confidential assessment material and is
> **deliberately not published** (it is git-ignored and was never committed). Without it the importer refuses to run, so
> there is no data to start with. A visitor can read the source, documentation and diagrams, but can only run the
> application with that workbook. The assessors receive a complete source package separately.

| Reviewer shortcuts | |
|---|---|
| Technical report (start here) | [docs/technical-report.md](docs/technical-report.md) ([PDF](docs/technical-report.pdf)) |
| Requirement-by-requirement status | [docs/requirements-coverage.md](docs/requirements-coverage.md) |
| Architecture diagrams (A–E) | [docs/diagrams/](docs/diagrams/README.md) |
| Run it | [Quick start](#8-quick-start-docker-compose) |
| Demonstration script | [docs/demo-recording-plan.md](docs/demo-recording-plan.md) |

## 1. Business problem

Poly Packaging's operational data (stock, vendors, purchase and sales orders, production) is scattered,
and staff cannot quickly ask "what is low, what is late, what should we order" or raise a compliant purchase
request. The prototype centralises the data in one ERP, enforces the company's approval and validation rules
in code, and lets employees use natural language, while keeping every financial decision with a human.

## 2. What is implemented

- **ERP:** customers, vendors, products, raw materials, purchase and sales orders, inventory with a movement
  ledger, employees, production orders, goods receipts, policies, notifications and an append-only audit log
  (25 tables, [diagram B](docs/diagrams/b-erd.svg)). The assessment workbook is imported with original IDs.
- **Workflows:** purchase request → threshold-routed Manager/Finance approval → purchase order → goods
  receipt → inventory update; duplicate and inactive-vendor prevention; sales-order hold review (BR01–BR07).
- **Assistant:** LangGraph + local Ollama `qwen3:8b` with 18 role-filtered typed tools: business
  intelligence, procurement (including email extraction) and operations (including policy search).
- **Human-in-the-loop:** the agent drafts; a person confirms; humans approve; the system executes. No agent
  tool can approve, create a PO, receive goods or release a hold.
- **Security:** server-side sessions, role × endpoint authorisation, field filtering, idempotency, audit.

## 3. Key architecture decisions

| Decision | Why |
|---|---|
| PostgreSQL fallback for Dynamics 365 | Tenant blocked custom tables; the brief permits it |
| Model has **no write authority** | Reads, extraction and drafts only; every write is a deterministic, transactional service |
| Confirmation by UI click via LangGraph `interrupt()` | Chat text can be manipulated; a click on an authenticated session cannot |
| Confirmed terms re-verified inside the write transaction | Prevents a draft confirmed at one price being saved at another |
| Local inference (Ollama) | Zero cost; data never leaves the machine |

## 4. Technology stack

| Component | Technology |
|---|---|
| Database | PostgreSQL 16.16 (Docker, `127.0.0.1:5433`) |
| API | Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, LangGraph, `uv` |
| Web | Next.js 16.5 (App Router), React 19, TypeScript, Tailwind CSS 4, shadcn/ui |
| LLM | Ollama `qwen3:8b` via `langchain-ollama`, on the **host** (`127.0.0.1:11434`), never in Compose |

## 5. Architecture

![System architecture](docs/diagrams/a-system-architecture.svg)

More: [agent governance (C)](docs/diagrams/c-agent-governance.svg) ·
[procurement sequence (D)](docs/diagrams/d-procurement-sequence.svg) ·
[Microsoft production target (E)](docs/diagrams/e-microsoft-production.svg). Editable Mermaid sources sit next to each image.

## 6. Prerequisites

- Windows 10/11 with **Docker Desktop** (Compose v2), **Git**. For the native path also **Python 3.12**,
  **uv** and **Node.js ≥ 20.9**.
- **Ollama** with the model installed: `ollama pull qwen3:8b` (about 5 GB). The assistant needs it; the
  rest of the ERP works without it. A multi-core CPU and 16 GB RAM are advisable, as responses can take
  seconds to about two minutes.
- The **original assessment workbook**, which is deliberately not in Git and not published: you need your own authorised
  copy of `Poly_Packaging_Sample_Dataset.xlsx`. Put it in `requirements/` (the importer reads it). **Without it the
  application cannot be initialised.** See
  [requirements/README.md](requirements/README.md). Verify with `.\scripts\verify-source-files.ps1`
  (it expects the assessors' original files and also checks the brief PDF if present).

All commands are **Windows PowerShell 5.1** compatible (no `&&`). Run them from the repository root unless a
`Set-Location` says otherwise.

## 7. Environment configuration

```powershell
Copy-Item .env.example .env
notepad .env
```

In `.env`, replace every `change-me-*` password (the three `PP_*`/superuser passwords and the matching
passwords inside the four database URLs) with your own. **Set `DEMO_USER_PASSWORD`** to a password of your
choice (at least 12 characters). It is deliberately empty in the template, and the seed refuses an empty
or weak value. Example generator:

```powershell
-join ((48..57)+(65..90)+(97..122) | Get-Random -Count 20 | ForEach-Object {[char]$_})
```

`.env` is git-ignored. Never commit it. PostgreSQL reads the database passwords **only when its data volume
is first created**; changing them later needs a new volume (see Shutdown for the safe options).

## 8. Quick start (Docker Compose)

> **Two different commands.** `docker compose up -d db` starts **PostgreSQL only** (use it for the native
> path). The full application (database, API and web) needs the `app` profile:
> `docker compose --profile app up -d --build`. Without `--profile app`, only the database starts.

```powershell
# 1. Ollama on the host (separate terminal, or already running as a tray app)
ollama pull qwen3:8b

# 2. Build and start db + api + web (first build takes a few minutes)
docker compose --profile app up -d --build
docker compose --profile app ps          # wait until db is "healthy" and api, web are "Up"

# 3. Load the data (first run only; idempotent; creates the six demo accounts)
docker compose --profile app run --rm api python -m seed all

# 4. Open the portal
start http://localhost:3000
```

The API container runs `alembic upgrade head` on start, then serves under a least-privilege database role.
Ollama is reached from the containers through `host.docker.internal`.

## 9. Alternative: native development mode

```powershell
docker compose up -d db                   # PostgreSQL only; wait for "healthy"
Set-Location services\api
uv sync --frozen
uv run alembic upgrade head
uv run python -m seed all                 # workbook import + labelled synthetic supplements + demo logins
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
# second terminal, repository root
Set-Location apps\web
npm ci
npm run dev                               # http://localhost:3000
```

Stop any Compose `api`/`web` first: both modes use ports 8000 and 3000 and share one database volume.
The importer validates the workbook and writes **nothing** if anything is wrong; rerunning it is safe.

## 10. URLs

| What | URL |
|---|---|
| Portal | http://localhost:3000 (assistant at `/assistant`) |
| API health / readiness | http://127.0.0.1:8000/api/health · `/api/health/ready` |
| API docs (OpenAPI) | http://127.0.0.1:8000/api/docs |
| Ollama | http://127.0.0.1:11434 |

## 11. Demo accounts

Seeded accounts are synthetic and development-only. Each signs in with the email below and **the
`DEMO_USER_PASSWORD` you chose in `.env`**. No password is stored in the repository. To change it later:
edit `.env`, then `uv run python -m seed rotate-demo-passwords` (native) or
`docker compose --profile app run --rm api python -m seed rotate-demo-passwords`.

| Email | Person | Role | Use it to |
|---|---|---|---|
| ravi@polypack.example | Ravi Menon | Employee | ask the assistant, raise requests; sees no finance |
| nadia@polypack.example | Nadia Farooq | Employee (Procurement) | receive goods |
| karan@polypack.example | Karan Shah | Manager | approve first level; review holds |
| laila@polypack.example | Laila Ahmed | Finance | approve above AED 25,000; receivables; audit |
| imran@polypack.example | Imran Qureshi | Administrator | audit trail; **no** commercial data, cannot approve |
| meera@polypack.example | Meera Das | Employee (Sales) | a second requester |

## 12. Suggested demonstration workflow

1. Sign in as **ravi**, open **Assistant**. Ask *Which raw materials are running low?* (uncovered
   shortages RM002, RM004, RM006), then *Which sales orders are delayed or blocked?*
2. Pick sample email **SYN-MAIL-002 → Extract & draft**: 2,000 kg Adhesive Solventless, AED 37,500, two
   approval levels. Nothing is saved yet. Click **Confirm & Submit** → PR-2026-005.
3. Sign in as **karan** → Approvals → approve; **laila** → approve (above AED 25,000) → PO-2026-104 is created.
4. **nadia** → the purchase order → receive 2,000 KG; Inventory shows 520 → 2,520 KG.
5. As ravi ask *Which customers have outstanding payments?* (refused); as laila (allowed, synthetic data).
6. **imran** → Audit trail shows each step with actor and outcome.

Local model responses take seconds to about two minutes. Write steps change data permanently, and BR06
refuses an identical request within 24 hours; to rehearse safely see *Isolated rehearsal* below.

## 13. Verification

Recorded results (M5/M5.5; the commands below reproduce them): 678 backend tests, 27/27 live local-model
evaluations (11/11 security-critical), browser checks 34/34, 52/52 and 12/12, TS01–TS08, and an
my own end-to-end acceptance run (self-reported). Details and their provenance: [technical report §12](docs/technical-report.md#12-verification-evidence).

> **The backend suite uses and wipes the `poly_erp_test` database.** It refuses any other database. Do not
> run it while you are keeping a rehearsal in `poly_erp_test`.

```powershell
Set-Location services\api
uv run pytest                       # real PostgreSQL, poly_erp_test only
uv run ruff check .
uv run alembic check
Set-Location ..\..\apps\web
npm run lint
npm run typecheck
npm run build
npm run smoke                       # needs API + web running (22 checks)
npm run smoke:business              # 102 checks
npm run browser                     # headless Chrome walkthrough, 4 roles (set BROWSER if needed)
```

Write-workflow and live-assistant browser scripts change data and must target a disposable instance
(`$env:WEB_URL="http://localhost:3001"; $env:WORKFLOWS_ON_DISPOSABLE_DATA="yes"; npm run browser:workflows`
and `node scripts/browser-assistant.mjs`). The live model evaluation is
`uv run python tests/agent_eval/eval_ollama.py` (from `services\api`). Browser scripts against the dev server
must use `localhost`, not `127.0.0.1`.

### Isolated rehearsal

Write workflows are permanent. Rehearse them on the disposable `poly_erp_test` database with a second
API/web pair on 8001/3001 (stop the 8000/3000 pair first; PostgreSQL stays up):

```powershell
# Terminal 1 - repository root
. .\scripts\use-rehearsal-db.ps1          # refuses anything but poly_erp_test
Set-Location services\api
uv run alembic upgrade head
uv run python -m seed reset --confirm-destroy poly_erp_test
uv run uvicorn app.main:app --host 127.0.0.1 --port 8001

# Terminal 2 - repository root
. .\scripts\use-rehearsal-db.ps1
Set-Location apps\web
npm run dev -- --port 3001                # http://localhost:3001
```

## 14. Shutdown

```powershell
# native mode: Ctrl+C in the API and web terminals, then:
docker compose --profile app stop         # stops db, api and web; KEEPS all data
```

Pass `--profile app` when stopping: without it, `api` and `web` are not addressed.
`docker compose --profile app down` removes the containers and **keeps** the database volume.
**Do not use `docker compose down -v` as routine shutdown**: `-v` deletes the database volume and every record in it.
Use it only if you deliberately want to start from nothing (then run step 3 of the quick start again).

## 15. Security architecture (summary)

- **Authentication:** Argon2id hashes; opaque server-side sessions (only a SHA-256 digest stored) in an
  httpOnly cookie; CSRF token; 15-minute lockout after five failures; 8 h absolute / 2 h idle expiry.
- **Authorisation:** enforced in every service (not only the route) by role and row scope; commercial and
  receivables fields filtered by permission; Administrators separated from commercial data.
- **Agent:** acts on behalf of the signed-in user with human-only permissions removed; tools filtered by role;
  email and document text treated as untrusted; deterministic grounding checks on answers.
- **Money and integrity:** drafts are non-binding; confirm re-verifies terms in the write transaction; PO
  creation is part of the final approval transaction; receipts are deduplicated durably; unique constraints back every rule.
- **Audit:** `audit_events` written in the same transaction as the action and append-only for the runtime
  database role. The API refuses to start under a role that could change it.
- All ports are bound to `127.0.0.1`. This is a prototype: HTTP on localhost, development-only credentials.

## Microsoft integration status

| Component | Status |
|---|---|
| PostgreSQL ERP, FastAPI services, LangGraph + Ollama assistant | **Implemented** |
| Outlook | **Simulated**: local sample mailbox (`services/api/seed/sample_emails/`) |
| SharePoint | **Simulated**: PostgreSQL full-text search over synthetic policies |
| Teams / email notifications | **Simulated**: outbox rows marked `SIMULATED_SENT` |
| Power Automate | **Equivalent**: deterministic Python workflow, not Power Automate |
| Dynamics 365, Dataverse, Microsoft Graph, Entra ID | **Architecture only**; see [diagram E](docs/diagrams/e-microsoft-production.svg) |

## 16. Known limitations

- **Latency:** CPU inference takes seconds to about two minutes per assistant turn.
- **Intermittent errors:** two proxy "socket hang up" errors were seen in my own acceptance testing; retries succeeded and the
  cause is undetermined (API console output was not saved).
- **Draft lifetime:** purchase drafts expire after 15 minutes by design.
- **Conversation state** is held in API memory: it is lost on API restart and cannot be shared across replicas;
  business data and audit are unaffected.
- The model can misread a question (for example it has routed "latest purchase order" to the pending-orders tool,
  and returned only *Planned* production orders). It can also propose parameters you did not state; the confirmation step exists
  for this reason.
- Receivables, policies, sample emails and demo logins are synthetic. "Sales" means order intake, not revenue.
- No senior approver exists, so requests above AED 100,000 enter a visible blocked state.

Full list: [technical report §13](docs/technical-report.md#13-known-limitations-and-production-considerations) and
the [M5.5 report](docs/m55-acceptance-report.md).

## 17. Key assumptions

Business time zone Asia/Dubai · BR05 uses the material-level reorder level · BR06 also rejects an identical *open*
request · departments without a manager route to the Procurement manager · administrators see no commercial values.

## 18. Documentation

| Document | Purpose |
|---|---|
| [technical-report.md](docs/technical-report.md) | Implementation, decisions, limitations (primary) |
| [requirements-coverage.md](docs/requirements-coverage.md) · [requirements-traceability.md](docs/requirements-traceability.md) | Final status vs. history of the 91 requirements |
| [diagrams/](docs/diagrams/README.md) | Five architecture diagrams with sources |
| [microsoft-feasibility.md](docs/microsoft-feasibility.md) | Environment findings and production integration design |
| [architecture-proposal.md](docs/architecture-proposal.md) · [dataset-analysis.md](docs/dataset-analysis.md) | Design and source-data analysis |
| [agent-tools.md](docs/agent-tools.md) · [agent-evaluation.md](docs/agent-evaluation.md) | Tool catalogue and live-model evaluation |
| [m1](docs/m1-implementation-report.md) … [m5](docs/m5-implementation-report.md) reports · [m55 acceptance](docs/m55-acceptance-report.md) | Milestone history and evidence |
| [user-acceptance-checklist.md](docs/user-acceptance-checklist.md) | Personal acceptance checklist |
| [risks-and-assumptions.md](docs/risks-and-assumptions.md) · [learning-and-defence-guide.md](docs/learning-and-defence-guide.md) | Risks; technical-review preparation |
| [submission-guide.md](docs/submission-guide.md) · [demo-recording-plan.md](docs/demo-recording-plan.md) | Submission and recording |

## Repository layout

```text
apps/web/                  Next.js portal and /assistant workspace
services/api/app/          core, models (25 tables), schemas, services, agents (LangGraph, 18 tools), api routes, integrations
services/api/migrations/   Alembic migrations (head 0004)
services/api/seed/         workbook importer, synthetic supplements, policy documents, sample emails
services/api/tests/        pytest suite (real PostgreSQL) and the live-model evaluation harness
infra/postgres/init/       first-run role and database creation
scripts/                   PowerShell helpers
docs/                      reports, diagrams, guides
requirements/              original assessment files (NOT in Git)
```
