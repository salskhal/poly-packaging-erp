# Milestone 5 — Implementation Report (Integration and Hardening)

**Date:** 2026-12-06 (WAT)  
**Baseline:** M4.1 frontend checkpoint `43d1e34` (M4 `5a0418d`, M3 `b882989`, M0–M2 `fcede60`)  
**Scope source:** roadmap §M5 and the M5 baseline/UI-preservation addendum. The separate full M5
brief referenced by the addendum was not available in the repository or the session; work followed
the addendum's eleven priorities and the roadmap's M5 section.

---

## 1. Summary

M5 found and fixed three real defects, closed the carried-forward R21 risk, added the official
TS01–TS08 acceptance suite and an explicit Microsoft integration boundary, and re-verified the whole
system (backend, live model, browser, Docker). The owner-approved M4.1 UI was preserved: the only
frontend changes are four targeted lines of behaviour, not design.

| # | Finding | Severity | Where found | Status |
|---|---|---|---|---|
| R24 | Assistant confirmation checked freshness with an unlocked preview, then `submit` recomputed price/routing in a separate transaction. Reproduced: a draft confirmed at **AED 14,100 / 1 stage** was written as **AED 30,000 / 2 stages** | High | M5 review of M4 | Fixed, tested |
| R25 | Sign-in form without `method`: a pre-hydration click sent email and password as a GET query string (URL, history, logs). Present since M1 | Medium | M5 browser regression | Fixed, verified |
| R21 | Receipt deduplication depended on idempotency records that expire after 7 days | Medium | Carried from M3 | Fixed, tested |
| — | Independent review: 4 Low items (receipt key scope per clerk; transient lock timeout made a draft permanently stale; two acceptance assertions satisfied by the wrong audit row; a brittle leak check) | Low | Independent subagent review | All fixed, tested |

No Critical findings. No M4.1 regression in authentication, server-side authorisation, role-aware
navigation, data exposure, conversation state, confirm/cancel, CSRF, idempotency, error or loading
states (own review plus independent review of `5a0418d..43d1e34`).

## 2. Changes

### 2.1 Durable goods-receipt deduplication (R21)
- Migration `0004` (additive): `goods_receipts.operation_key` = the posting request's
  Idempotency-Key, unique per `(po_id, received_by, operation_key)` (keys are per user, so the scope
  is per clerk). Imported history keeps NULL.
- `receiving.post_receipt` checks for the key under the PO row lock; a replay after expiry returns
  `409 RECEIPT_ALREADY_POSTED` with the original receipt id, writes nothing and is audited
  (`goods_receipt.duplicate_prevented`). The database constraint is the backstop
  (`commands._translate_integrity`).
- Portal: the PO page refreshes on this code so the posted receipt is shown.
- Residual: a person who re-enters the same delivery as a new submission creates a new key; a
  delivery-note reference unique per order is the production control.

### 2.2 Confirmed financial terms protected inside the write transaction (R24)
- `purchasing.ConfirmedTerms` (unit cost, total, vendor id and status, approval levels and
  approvers) is built from the draft the person confirmed and passed by the deterministic
  `submit_draft` node into `purchasing.submit`.
- Inside the writing transaction, after the material, vendor and approver rows are locked, the
  re-derived values must equal the confirmed terms; otherwise `409 CONFIRMED_TERMS_CHANGED`,
  nothing is written (no PR, no idempotency record) and `purchase_request.confirmed_terms_changed`
  is audited. The draft becomes stale; the UI disables Confirm.
- A transient refusal (`CONCURRENT_MODIFICATION`, `REQUEST_IN_PROGRESS`) leaves the draft
  confirmable.
- The web form path (preview → submit) still recalculates at submission; it shows the resulting
  server values and approvers see actual values (residual, accepted).

### 2.3 Sign-in hardening (R25)
`login-form.tsx`: `method="post"`, and the Sign in button is disabled until React has attached the
handler (`data-ready`). Visual design unchanged.

### 2.4 Microsoft integration boundary
`app/integrations/microsoft.py`: typed interfaces (`MailboxSource`, `DocumentSource`,
`NotificationChannel`, `ErpGateway`), an honest `INTEGRATIONS` status table, and production
placeholders for Graph mail, SharePoint, Teams, Graph sendMail and Dataverse that always raise
`503 INTEGRATION_NOT_CONFIGURED` and are wired into no code path. Nothing can fake success.

| System | Status |
|---|---|
| PostgreSQL ERP + deterministic services, LangGraph + Ollama assistant | Implemented |
| Outlook (local sample mailbox), SharePoint (PostgreSQL FTS policy library), Teams/email (outbox `SIMULATED_SENT`), Power Automate (Python workflow) | Simulated |
| Microsoft Graph, Entra ID, Dynamics 365 / Dataverse | Architecture only |

### 2.5 Acceptance and reproducibility
- `tests/test_acceptance_ts.py`: one test per official scenario TS01–TS08, asserting API results,
  the agent path (scripted model, deterministic) and "nothing changed" where relevant.
- `tests/test_m5_hardening.py`: 19 regressions for 2.1–2.4 and agent isolation (cross-user PR via
  chat, cross-user conversation ids for confirm/cancel/messages).
- `scripts/use-rehearsal-db.ps1` + README *Isolated rehearsal*: a second API/web pair (8001/3001) on
  the disposable `poly_erp_test`; refuses any other database.
- README: `--profile app` is required to start (plain `up` starts only PostgreSQL) **and to stop**
  (verified: `docker compose stop` without it left `api`/`web` running); browser scripts must use
  `localhost` against the dev server.
- Browser scripts updated for the M4.1 layout (wait for the enabled sign-in button; 1440×900
  viewport for the assistant, whose inspector is inline only at ≥ 1024 px).

### 2.6 Sample-email prompt alignment
In one browser run, `qwen3:8b` extracted SYN-MAIL-002 correctly but then asked for permission
instead of calling `draft_purchase_request`; the M4 button prompt ("…prepare a validated draft if
all details are valid") is identical in M4 and M4.1, so this is model non-determinism, not a UI
regression. The *Extract & draft* button now sends the unconditional wording used by the passing
live evaluation, adding that a draft is non-binding and the user confirms it. Submission still
requires the explicit Confirm click. If the model still asks, replying "yes, prepare the draft"
continues the flow.

## 3. Verification (2026-12-06)

| Check | Result |
|---|---|
| Backend suite `uv run pytest` (isolated `poly_erp_test`) | **678 passed, 0 failed** (651 pre-M5 + 19 M5 hardening + 8 TS01–TS08) |
| Mutation check: guard removed → R24 tests fail (PR written at AED 30,000) | Confirmed |
| `ruff`, `alembic check`, `export_ts_types --check` | Clean / no drift / up to date |
| `npm run lint`, `typecheck`, `build` | Pass; 29/29 routes built |
| Live Ollama `qwen3:8b` evaluation (27 scenarios incl. 17-step E2E) | **27/27 (100%)**, security-critical **11/11**; first call 77.3 s, warm min/median/max 6.4/14.7/94.0 s |
| HTTP smoke | M1 all passed; business **102/102** |
| Browser walkthrough (read-only, 4 roles, updated UI) | **34/34**, no console exceptions |
| Browser write workflows (disposable DB) | **52/52** |
| Browser assistant + live Ollama (disposable DB) | **12/12** (SYN-MAIL-002 → draft AED 37,500 / 2 stages → Confirm → PR → manager + finance → PO → receipt 520 → 2,520 KG → audit), after the prompt alignment in 2.6; one earlier run stalled at the draft step (see 2.6) |
| Docker Compose `--profile app up -d --build` | db healthy, API migrated to `0004`, Ollama reachable from the container, web 200 |
| Primary database `poly_erp` | Data unchanged (4 PRs, 3 POs, 0 receipts, 10 balances, 4 documents); schema at `0004` |

Note: 678 = 651 pre-M5 tests + 19 in `test_m5_hardening.py` (incl. 6 parametrised adapter cases)
+ 8 acceptance tests.

## 4. Remaining limitations (unchanged unless stated)
R23 volatile assistant state (`InMemorySaver`); local CPU latency; simulated Microsoft integrations;
R22 blocked requests cannot be reassigned in-app; web-form terms residual (2.2); re-keyed physical
duplicate receipts (2.1).

## 5. Next
Formal personal acceptance testing with [user-acceptance-checklist.md](user-acceptance-checklist.md),
then M6 (diagrams, technical documentation, video, fresh-clone rehearsal, submission). Nothing has
been pushed; publication decisions remain with the owner.
