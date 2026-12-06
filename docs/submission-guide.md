# Submission Guide

Status: 2026-12-07 (WAT, early hours). Placeholders in `⟦double brackets⟧` are filled in by me before sending; no URL below
exists yet and none has been invented.

## 1. Deliverables and delivery method

| # | Deliverable | Where | Status |
|---|---|---|---|
| 1 | Working application and AI assistant | Source ZIP (below) and README → [Quick start](../README.md#8-quick-start-docker-compose) | Ready; fresh-clone rehearsal passed (section 4) |
| 2 | Source repository | ⟦GitHub link⟧: public repository `salskhal/poly-packaging-erp`, **only after a final disclosure review** | Not yet published |
| 3 | Source package | `Khalid_Salman-Yusuf_ERP_Agentic_AI_Assessment.zip`, sent directly to the assessors in the assessment WhatsApp group | Built (section 5) |
| 4 | Architecture diagrams | [docs/diagrams/](diagrams/README.md) (A–E: Mermaid source, SVG, PNG); also in the report PDF | Done |
| 5 | Technical report | [technical-report.md](technical-report.md) and [technical-report.pdf](technical-report.pdf) | Done |
| 6 | Demonstration video (5–10 min) | ⟦Google Drive link⟧ | I am recording it: [plan](demo-recording-plan.md) |
| 7 | Portfolio article | ⟦article link⟧ | Optional; not part of the submission |

Supporting: [requirements coverage (91 rows)](requirements-coverage.md) · [verification evidence](technical-report.md#12-verification-evidence) ·
[known limitations](technical-report.md#13-known-limitations-and-production-considerations) · [M5.5 acceptance report](m55-acceptance-report.md).

**The supplied workbook is not part of the public repository or of this guide's links.** The application cannot be initialised without
it (README, notice at the top). The assessors already hold the workbook; the README tells them to place it in `requirements/`.

## 2. Text for the submission message (edit freely)

> Source package: attached ZIP (`Khalid_Salman-Yusuf_ERP_Agentic_AI_Assessment.zip`). Technical report: `docs/technical-report.pdf` (also attached).
> Demonstration video (⟦duration⟧): ⟦Google Drive link⟧. Repository: ⟦GitHub link, if published⟧.
> Setup: README "Quick start" (Docker Compose with `--profile app`; needs Ollama with `qwen3:8b` and the assessment workbook placed in `requirements/`).
> Dynamics 365 was not available to me (I could sign in and inspect the environment but could not provision it), so I used the brief's PostgreSQL fallback. Outlook, SharePoint and Teams are simulated; Dynamics 365, Dataverse, Graph and Entra ID are proposed architecture only. Every status and the known limitations are in the README and the report (section 13).

## 3. Verification evidence (what exists and where it comes from)

| Class | Evidence |
|---|---|
| Recorded automated results | 678 backend tests; 27/27 live-model evaluations (11/11 security-critical); browser 34/34, 52/52, 12/12; TS01–TS08. Source: [M5 report §3](m5-implementation-report.md), `services/api/tests/agent_eval/last_eval_results.json` |
| Self-reported | My personal acceptance run: [M5.5 report](m55-acceptance-report.md) |
| Database/audit corroboration | Rehearsal records and audit rows match my account |
| Newly executed during submission preparation | Fresh-clone Docker rehearsal (section 4); HTTP smoke 22/22 and business smoke 102/102 against that fresh stack; one live assistant query; a recording environment smoke test; repository audit; link and archive checks |
| Not re-run | The full pytest suite and live evaluation (they wipe `poly_erp_test`, which holds my acceptance rehearsal) |

## 4. Fresh-clone rehearsal

Commit hashes in the documentation refer to the final history, which was rewritten once for metadata only (commit trailers and author email); every commit's file tree is identical to the one I tested.

Performed in a separate directory from a local clone of the repository at commit `7e4eee6` (a documentation-only
commit; the implementation is unchanged since `f12cb97`), following the README Docker path, with isolated names so the existing databases (`poly_erp`,
`poly_erp_test`, `shots_erp`) were not touched.

| Step | Result |
|---|---|
| `git clone`; workbook and brief copied into `requirements/` | OK; `verify-source-files.ps1` reported both files OK |
| `.env` from `.env.example`; new random passwords; `DEMO_USER_PASSWORD` chosen | OK. Isolation: database `fresh_erp`, host port 5443, Compose project `polyfresh` (own volume) |
| `docker compose -p polyfresh --profile app up -d --build` | OK, about 5.4 minutes for the first build; db healthy, api and web up |
| Migrations | OK; readiness reports schema revision `0004` |
| `python -m seed all` (in the api container) | OK; counts match the source (including 6 user accounts, 6 invoices, 4 documents, 14 chunks) |
| API health and readiness | `ready`; database reachable; Ollama reachable with `qwen3:8b` installed |
| Frontend | `/login` 200 |
| Demo authentication | All six accounts signed in (smoke 22/22) |
| Representative business checks | Business smoke 102/102 (every page per role, restrictions) |
| Representative assistant queries (employee account) | "Which raw materials are running low?" returned the expected set (5 below reorder; uncovered RM002, RM004, RM006) in 75 s cold. "Which customers have outstanding payments?" was declined with no figures (124 s) |
| Documentation links | Relative links and anchors checked across README and `docs/`; after fixes, 0 broken |
| Shutdown | `docker compose -p polyfresh --profile app stop`; **no** `down -v` |

Not rehearsed: the native (non-Docker) path in the clone, and the write workflow and the confirmation flow in
the browser (these were covered by the M5 browser scripts and my own acceptance testing, not repeated here).

**Manual prerequisites a reviewer needs:** Docker Desktop, Ollama with `qwen3:8b` (about 5 GB) running on the host,
the assessment workbook in `requirements/`, and a `.env` with their own passwords and `DEMO_USER_PASSWORD`.
**Deviation from the README for isolation only:** the `-p polyfresh` project name and different ports/database
names in `.env`; a reviewer using the defaults needs neither.

Leftovers from the rehearsal (to remove later): folder `poly-erp-fresh-clone`, stopped containers
and volume of Compose project `polyfresh`. `docker compose -p polyfresh --profile app down -v`
would remove those but is a destructive volume command, so it was not run.

## 5. Source ZIP

`Khalid_Salman-Yusuf_ERP_Agentic_AI_Assessment.zip` is built with `git archive` from the final commit, so it contains exactly the tracked
source and nothing else: application source (`apps/web`, `services/api`), dependency manifests and lockfiles, Docker and Compose files,
`.env.example` (no real `.env`), migrations, seed code and synthetic supplements, scripts, README, the technical report (Markdown and PDF),
all diagrams (sources and renders) and the supporting documentation. It excludes `.git`, `.env`, `node_modules`, `.venv`, `.next`, caches,
database dumps, logs, model files and the assessment workbook and brief. If the assessors want the workbook included, I can add it to
the direct package only.

## 6. Manual actions, in order

1. Record the video ([plan](demo-recording-plan.md)) and upload it to Google Drive; paste the link above.
2. Decide on the public repository after the disclosure review; if approved, publish, then paste the link.
3. Send the ZIP, the report PDF, the video link and (optionally) the repository link in the assessment WhatsApp group.

Deadline note: the received date is Friday 4 December 2026; the assumed deadline (Monday 7 December, about 12:08 WAT) is **not
independently confirmed**. My internal target is 09:00 WAT.
