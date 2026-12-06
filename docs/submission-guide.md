# Submission Guide

Status as of 2026-12-07 (WAT, early hours). **Nothing has been pushed or published.** Placeholders in
`⟦double brackets⟧` must be replaced by the owner; no URL below has been created.

## 1. Deliverables (assessment section 7)

| # | Deliverable | Location | Status |
|---|---|---|---|
| 1 | Working application and AI assistant | README → [Quick start](../README.md#8-quick-start-docker-compose) | Ready; fresh-clone rehearsal passed (section 4) |
| 2 | GitHub repository | ⟦https://github.com/salskhal/poly-packaging-erp⟧ (proposed, **not created**) | Local repository ready; needs owner approval (section 6) |
| 3 | Architecture diagram | [docs/diagrams/](diagrams/README.md) (A–E, Mermaid + SVG + PNG) | Done |
| 4 | Demonstration video (5–10 min) | ⟦video link⟧ | **Owner to record**: [plan](demo-recording-plan.md) |
| 5 | Brief technical documentation | [technical-report.md](technical-report.md) / [PDF](technical-report.pdf) | Done |

Supporting: [requirements coverage (91 rows)](requirements-coverage.md) · [verification evidence](technical-report.md#12-verification-evidence) ·
[known limitations](technical-report.md#13-known-limitations-and-production-considerations) · [M5.5 acceptance report](m55-owner-acceptance-report.md).

## 2. Text for the submission message (edit freely)

> Repository: ⟦GitHub link⟧ (private; reviewer access arranged as described below)
> Demonstration video (⟦duration⟧): ⟦video link⟧
> Technical report: `docs/technical-report.md` (PDF alongside). Architecture diagrams: `docs/diagrams/`.
> Setup: README "Quick start" (Docker Compose with `--profile app`; needs Ollama with `qwen3:8b` and the assessment workbook in `requirements/`).
> Dynamics 365 was not available in my tenant, so I used the brief's PostgreSQL fallback; Outlook, SharePoint and Teams are simulated, and Dynamics/Dataverse/Graph/Entra are architecture only. Every status is stated in the README and report. Known limitations are in report section 13.

## 3. Verification evidence (what exists and where it comes from)

| Class | Evidence |
|---|---|
| Recorded automated results (M5) | 678 backend tests; 27/27 live-model evaluations (11/11 security-critical); browser 34/34, 52/52, 12/12; TS01–TS08. Source: [M5 report §3](m5-implementation-report.md), `services/api/tests/agent_eval/last_eval_results.json` |
| Owner-reported | Personal acceptance run: [M5.5 report](m55-owner-acceptance-report.md) |
| Database/audit corroboration (M5.5) | Rehearsal records and audit rows match the owner's account |
| **Newly executed in M6** | Fresh-clone Docker rehearsal (section 4); HTTP smoke 22/22 and business smoke 102/102 against that fresh stack; one live assistant query; repository audit; documentation link check |
| Not re-run in M6 | The full pytest suite and live evaluation (they wipe `poly_erp_test`, which holds the owner rehearsal) |

## 4. Fresh-clone rehearsal

Performed in a separate directory from a local clone of the repository at commit `2e9ff43` (M6 documentation
commit), following the README Docker path, with isolated names so the existing databases (`poly_erp`,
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
the browser (these were covered by the M5 browser scripts and the owner's acceptance, not repeated here).

**Manual prerequisites a reviewer needs:** Docker Desktop, Ollama with `qwen3:8b` (about 5 GB) running on the host,
the assessment workbook in `requirements/`, and a `.env` with their own passwords and `DEMO_USER_PASSWORD`.
**Deviation from the README for isolation only:** the `-p polyfresh` project name and different ports/database
names in `.env`; a reviewer using the defaults needs neither.

Leftovers from the rehearsal (yours to remove when you wish): folder `poly-erp-fresh-clone`, stopped containers
and volume of Compose project `polyfresh`. `docker compose -p polyfresh --profile app down -v`
would remove those but is a destructive volume command, so it was not run.

## 5. Repository security and hygiene audit

| Check | Result |
|---|---|
| Tracked files (240 + M6 additions) | Source, docs, lockfiles, scripts only |
| Assessment PDF and workbook | **Not tracked** (git-ignored, `requirements/*`); required locally by the importer (`WORKBOOK_PATH`); never in history |
| `.env` | Ignored, never tracked. The real database and demo passwords do not occur anywhere in the history (searched all commits) |
| `.env.example` | Placeholders only; `DEMO_USER_PASSWORD` empty |
| Tokens/keys (GitHub, API, SSH, cloud) | None found in any commit |
| Database dumps, logs, model files | None tracked; dumps live outside the repository |
| Caches, `.venv`, `node_modules`, `.next` | Ignored, not tracked |
| Personal absolute paths | None in tracked files |
| Large files | Largest is `package-lock.json` (268 KB); diagram PNG/SVG and the report PDF (about 0.7 MB) are intentional |
| Commit metadata | 6 commits by `salskhal`; the commit author email is your personal address, so it is in the history; see decision 4 below |

**No secret has entered Git history. No publication blocker was found.**

## 6. GitHub preparation (for explicit owner approval; nothing below has been run)

Preflight: `git` identity `salskhal` (author email configured); GitHub CLI 2.106.1 is on PATH
(`C:\Program Files\GitHub CLI`) and authenticated as `salskhal`; no remote is configured; branch `main`.

| Item | Proposal |
|---|---|
| Repository name | `poly-packaging-erp` |
| Owner / visibility | `salskhal`, **private** |
| Description | "ERP prototype with a governed agentic AI layer (PostgreSQL, FastAPI, Next.js, LangGraph, Ollama)" |
| Contents | The repository as committed. Assessment brief and workbook stay out (reviewers have their own copies) |

Commands (run only after you approve):

```powershell
Set-Location <repository root>
git status                                    # must be clean
gh repo create salskhal/poly-packaging-erp --private --source . --remote origin --description "ERP prototype with a governed agentic AI layer"
git push -u origin main
gh repo view salskhal/poly-packaging-erp --json visibility,url     # confirm PRIVATE
```

**Reviewer access:** a private repository needs the reviewer's GitHub username or email:
`gh api -X PUT repos/salskhal/poly-packaging-erp/collaborators/⟦reviewer-username⟧ -f permission=pull`
(read-only), or Settings → Collaborators. If the assessors want a public link, make that an explicit second
decision: the content contains no assessment files or secrets, but the brief is confidential, so keep it
private unless they say otherwise. As a fallback, `git archive --format=zip -o poly-packaging-erp.zip HEAD`
produces a clean snapshot without the ignored files.

**Decisions needed from you:**
1. Approve creating the private repository and pushing `main`.
2. Provide the reviewer's GitHub username/email (or choose the zip fallback).
3. Confirm whether the assessors already have the workbook (the README tells reviewers to place it in `requirements/`).
4. Your personal email is in the 6 commit author lines. Leaving it is acceptable for a private repository; changing it
   means rewriting history (`git filter-repo`), which I will not do without your approval. Prefer: leave it for now.

## 7. Manual actions for the owner, in order

1. Read the closeout report; approve or amend the GitHub plan.
2. Record the video using [demo-recording-plan.md](demo-recording-plan.md); upload it privately/unlisted; paste the link above.
3. Push, add the reviewer, verify the repository page signed out (it should be unreachable) and as the reviewer if possible.
4. Fill the placeholders, send the submission message. The portfolio article is optional and not part of this milestone.

Deadline note: the received date is Friday 4 December 2026; the assumed deadline (Monday 7 December,
about 12:08 WAT) is **not independently confirmed**. Your internal target is 09:00 WAT.
