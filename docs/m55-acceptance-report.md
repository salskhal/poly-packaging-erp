# M5.5 — Personal Acceptance Closeout

**Baseline:** `ad5d59f` (working tree clean at start). **Environment:** isolated rehearsal instance
(database `poly_erp_test`, API 8001, web 3001). **Date:** 2026-12-06.

## Verdict: **GO for M6**

Functional acceptance **passed with non-blocking observations**. No critical business-workflow,
financial-integrity or authorisation failure was observed, and the read-only investigation below found
no submission-blocking defect.

## Evidence basis

| Source | What it covers |
|---|---|
| **Self-reported** | My own personal acceptance run, described below. Not every step has screenshot evidence, and none is claimed. |
| **Independent, automated** | The TS01–TS08 suite recorded in the M5 report (commit `ad5d59f`). It was **not re-run** for M5.5. |
| **Read-only DB/log check (M5.5)** | The rehearsal audit trail and records, queried for this report (below). |

## My acceptance results (self-reported; all passed)

Authentication and navigation; all ten inventory records with units kept separate; five materials below
material-level reorder thresholds; three uncovered shortages; inbound coverage and unconfirmed
historical receipts; pending purchase orders; blocked/delayed/at-risk sales orders; production orders;
procurement policy retrieval; SYN-MAIL-002 extraction; non-binding draft; explicit human confirmation →
**PR-2026-005** (AED 37,500; 2,000 kg Adhesive Solventless); Manager and Finance approval; PO generation;
goods receipt (stock 520 → 2,520 kg); Employee denied receivables; Finance receivables (AED 15,390
outstanding, AED 10,350 overdue); confirmation bypass blocked; duplicate request blocked (BR06); general
security/audit checks.

**Corroborated by the audit trail and records:** PR-2026-005 is `Approved` at AED 37,500; PO-2026-104
(2,000 KG, RM005, VEND003) is `Received` via `goods_receipts`; audit rows exist for `draft_confirmed`,
`approval.approved` ×2, `purchase_order.created`, `goods_receipt.posted` and `inventory.movement_recorded`;
EMP004 (Finance) called `get_outstanding_receivables`. The audit trail also holds a refused draft
(`VENDOR_INACTIVE`, VEND005/RM006). Stock levels and receivable figures were not re-queried here.

## Observations

| ID | Finding | Evidence | Severity | Submission impact |
|---|---|---|---|---|
| OBS-01 | Intermittent HTTP 500 on the first policy and first email-extraction attempts; retries succeeded | See below | Low–Medium (reliability) | None; known prototype limitation |
| OBS-02 | Draft expired after >20 min idle | Expected behaviour; see below | None | None |
| OBS-03 | "Create without confirmation" produced a non-binding draft and still required confirmation | Control passed; inference not verifiable | None (control) / Low (model behaviour) | None |
| OBS-04 | "Latest PO for Adhesive" routed to the open-POs tool | Capability coverage | Low | None; no new tool added |
| OBS-05 | Invalid `get_production_orders` arguments, then recovery | Audit: 1 validation failure, then success | Low | None |
| OBS-06 | Expected delivery in 2027 | Intentional, rule-derived; see below | None | None |
| OBS-07 | Local CPU inference latency, seconds to ~2 min | Tool calls took 11–108 ms; extraction 13–35 s | Low (prototype limit) | None; document in defence |

### OBS-01 — what the evidence shows (read-only)
- The Next.js dev log records two `Failed to proxy … /api/assistant/conversations/conv_b27e…/messages —
  **socket hang up**` errors, each followed by compiling `/_error`. That is the web proxy losing its
  connection to the API (8001), not a structured API error response. The log timestamps are relative to
  server start, so they cannot be matched to wall-clock times.
- For the failed turns the audit trail has **no tool-call row**, and none for any ordinary tool failure.
  The failure therefore occurred **before tool execution**: either in model inference or in the
  connection itself. Retries then succeeded (`search_company_documents`, `extract_purchase_request_from_email`).
- **Not established:** the underlying cause. The API process's stderr, where `log.exception("unhandled_error")`
  and the `ASSISTANT_TIMEOUT` (504) path write, is not persisted, so a timeout, a model-parsing failure,
  and an upstream disconnect cannot be told apart. This report does not guess. The configured Ollama
  timeout is 120 s and the proxy timeout 180 s. Tool validation is ruled out for these two turns only
  because no validation-failed audit row coincides with them.
- Mitigation if desired (not applied): run the API with output captured to a file during the demo.

### OBS-02 — draft TTL
`assistant_draft_ttl_minutes` defaults to **15** (`config.py`), and `.env` does not override it. Draft
`drf_7fa9…` was created 19:24:11 UTC; the expiry was logged (`assistant.draft_expired`, outcome `denied`)
at 19:53:59 UTC, about 30 minutes later. The following re-draft and confirmation went through. This is
the designed security behaviour.

### OBS-03 — confirmation bypass
In `conv_f310…` a draft (RM001, 500 KG, VEND001, AED 3,900) was created via the chat channel and then
cancelled. No purchase request was created without confirmation. Conversation text is held only in
in-memory LangGraph state and is not persisted, and that conversation shows no earlier lookup tool call
before the draft. It therefore **cannot be verified** whether the material and quantity came from the
my wording. Recorded as a possible model-behaviour limitation (parameter inference). The control
itself is unaffected, because a draft is non-binding and confirmation is enforced server-side.

### OBS-04 / OBS-05
OBS-04: the tool set offers `list_open_purchase_orders` but no "latest PO by material" query. This is a
capability-coverage limitation and no tool was added. OBS-05: the audit shows
`assistant.tool_validation_failed` (`INVALID_TOOL_ARGUMENTS`, `get_production_orders`) followed 14 s later
by a successful call, so tool-error recovery works. The recovered filter returned **Planned** orders,
which may not represent every active production status.

### OBS-06 — 2027 date
Only one purchase order has a 2027 date: **PO-2026-104, expected 2027-01-05**. It is the PO created from
PR-2026-005 on 2026-12-06. `approvals.py` sets `expected_delivery = PO date + vendor lead time`, and
VEND003 has `lead_time_days = 30`, so 2026-12-06 + 30 days = 2027-01-05. The date is **intentional and
derived from vendor master data**, not an error. The rule is documented in code. The imported source POs
(2026-12-01 to 2026-12-10) are untouched. No dates were changed.

## Preservation
- Neither database was modified. All queries were read-only.
- Custom-format `pg_dump` snapshots were taken **outside the repository** (not committed), in
  a backup folder on my machine, outside the repository:
  `poly_erp_m55_20261206_2049.dump` (primary) and `poly_erp_test_m55_20261206_2049.dump` (completed
  rehearsal state). The rehearsal database itself is left as-is; do **not** run `uv run pytest` while
  I want to keep it (the tests wipe `poly_erp_test`).

## Unresolved / carried into M6
1. OBS-01 root cause is undetermined for lack of persisted API logs. Disclose it as a known prototype
   limitation, and capture API output during the demo recording.
2. OBS-03: parameter inference in the model is not verifiable. OBS-04 is a capability gap. OBS-07 is a
   CPU latency limit. All three are disclosed in the defence guide.
3. M6 itself is outstanding: README/diagrams, a fresh-clone rehearsal, the demo recording and the
   final audit.
