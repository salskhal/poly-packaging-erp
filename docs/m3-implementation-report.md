# M3 Implementation Report — Transactional Business Workflows

**Date:** 2026-12-05 · **Baseline:** commit `fcede60` (M0–M2).
**Not in M3 (by instruction):** LangGraph, any model inference, the AI assistant, live Microsoft
services, external messages. None of these exist in the code.

## 1. What works

Every item below runs through the web portal and the HTTP API without a language model.

| Capability | Status | Main evidence |
|---|---|---|
| Purchase request creation, preview, validation, cancellation | Implemented and verified | `test_m3_requests.py`, browser workflow |
| BR01–BR03 threshold routing, BR04 inactive vendor, BR06 duplicates | Implemented and verified | `test_m3_requests.py`, `test_m3_transactions.py` |
| Sequential human approvals, rejection, missing approver | Implemented and verified | `test_m3_approvals.py` |
| Imported in-flight approvals (D6) | Implemented and verified | `test_m3_approvals.py` |
| Purchase order creation on final approval | Implemented and verified | `test_m3_approvals.py`, `test_m3_transactions.py` |
| Goods receipt, balances, movement ledger, reorder reclassification | Implemented and verified | `test_m3_inventory.py` |
| BR07 hold review and release (closes R20) | Implemented and verified | `test_m3_holds.py` |
| Idempotency and concurrency control | Implemented and verified on real PostgreSQL | `test_m3_transactions.py` |
| In-app notifications | Implemented and verified | `test_m3_security.py`, browser workflow |
| Email / Teams | **Simulated** (outbox rows only; nothing is sent) | `outbound_messages`, labelled in the UI |
| Audit trail and role-aware viewer | Implemented and verified | `test_m3_security.py` |
| Microsoft 365 / Dynamics 365 / Power Automate | **Not connected** (architecture only) | — |
| AI assistant | **Not built** (M4) | — |

## 2. Services and endpoints

Routers in [workflow.py](../services/api/app/api/routes/workflow.py) are thin. Every rule lives in a
service that checks its own authorisation, so an M4 tool calling the service gets the same checks.

| Endpoint | Service | Who |
|---|---|---|
| `POST /api/purchase-requests/preview` | `purchasing.preview` (never commits) | `pr:create` |
| `POST /api/purchase-requests` | `purchasing.submit` | `pr:create`; the caller is the requester |
| `POST /api/purchase-requests/{id}/cancel` | `purchasing.cancel` | the requester only, human |
| `POST /api/approvals/{step_id}/decision` | `approvals.decide` | the assigned, still-eligible approver, human |
| `POST /api/purchase-orders/{id}/receipts` | `receiving.post_receipt` | `receipt:create` **and** a receiving department, human |
| `POST /api/sales-orders/{id}/hold-review` | `holds.review` | `so:hold_review` (Manager, Finance), human |
| `POST /api/sales-orders/{id}/release` | `holds.release` | same |
| `GET /api/resolve/{material\|vendor}?q=` | `purchasing.resolve` | `catalog:read`; returns candidates, never guesses |
| `GET /api/notifications`, `POST /api/notifications/{id}/read` | `notifications` | own records only |
| `GET /api/audit` | `audit_view.list_events` | `audit:read_all` (Finance, Admin) |

There is **no** endpoint that creates a purchase order, edits a balance or changes a sales order
status directly. `test_only_allowlisted_routes_change_data` fails if a new mutating route appears.

Commands need a session, CSRF token, an allowed Origin and an `Idempotency-Key` header. Request
bodies reject unknown fields, so requester, approver, role, actor type, value and status cannot be
supplied by a client.

## 3. State transitions

```
Purchase request
  submit ─► Pending Manager Approval ─► Pending Finance Approval ─► Pending Senior Approval
                     │                          │                             │
                     └── final required approval ────────────────────────────► Approved  (+ purchase order)
  any pending stage ─ reject ─► Rejected
  any open state    ─ requester cancels ─► Cancelled
  no eligible approver for a required stage ─► Approval Blocked ─► (cancel and resubmit)

Approval step      Waiting ─► Pending ─► Approved | Rejected      (also Blocked, Cancelled)
Purchase order     Open ─► Partially Received ─► Received         (only through goods receipts)
Sales order        On Hold ─ review (authorise) ─► On Hold ─ release ─► Released
```

## 4. Approval policy and eligibility

- **Value** = quantity × the material's recorded unit cost, rounded half-up to 0.01 AED.
- **Stages** come from the active `approval_policies` rows: department manager always; Finance
  strictly above AED 25,000; Senior strictly above AED 100,000. Exactly 25,000 needs one stage.
- **Department approver** comes only from `department_approvers` (the Procurement fallback rows are
  explicit data). **Finance approver:** the account whose source role is Finance Manager first, then
  lowest employee id. **Senior:** none in the supplied data.
- **Ineligible:** the requester, inactive employees, disabled accounts, the wrong application role
  (administrators included) and anyone who approved an earlier stage.
- Eligibility is re-read at decision time, with the rows locked. Role or status changes take effect
  immediately.
- **No eligible approver:** the request is recorded as `Approval Blocked`; administrators and the
  requester are notified. Nothing is auto-approved and no stage is skipped. Reassigning a blocked
  request is not built: an authorised configuration change is followed by cancel and resubmit.
- If thresholds are tightened after submission, the missing stage is appended before a PO can exist.
- A vendor deactivated, or a unit mismatch appearing, after submission prevents approval; rejection
  remains possible.
- A refused approval changes no business state (the refusal is audited).

**Imported in-flight requests (D6).** Before an approval can advance, the imported history is
validated: step order, required levels, that each imported approved step names an approver who holds
the right role today with an approving source decision, and that no one approved their own request or
two stages. Earlier decisions are not replayed. Missing later stages are added. Inconsistent history
returns `IMPORTED_HISTORY_INVALID` and cannot advance (it can be rejected or cancelled). Imported
rows with no unit cost produce a PO with a null unit cost; nothing is invented.

**Purchase order.** Created only inside the final approval's transaction; expected delivery = business
date + vendor lead time; `UNIQUE(purchase_request_id)` backs one PO per request.

## 5. Duplicate detection (BR06, D7)

A submission is refused (`409 DUPLICATE_SUSPECTED`) when the same requester, vendor, material and
quantity already exists and is either still open, or was submitted within the last 24 hours
(inclusive). Imported rows carry only a date, so they are treated conservatively (request date on or
after the business date 24 hours ago). A transaction-level advisory lock serialises identical
submissions; the partial unique index on open requests is a second barrier. There is no override.

## 6. Transactions, idempotency and concurrency

[commands.py](../services/api/app/services/commands.py) gives every command one database
transaction holding the idempotency record, the state change, audit events, notifications and
outbox rows. A refusal is rolled back and then audited separately. Only successes are stored.

- Keys are scoped to user and operation. Same key and same payload returns the stored result with
  `Idempotent-Replay: true`; a different payload or operation returns `409 IDEMPOTENCY_KEY_REUSED`.
- Authorisation is re-checked before a stored result is replayed.
- Row locks: request → steps → reference rows; purchase order → balance; sales order → customer →
  product. Deadlocks and lock timeouts become `CONCURRENT_MODIFICATION`.
- Decisions carry the request `version` the approver saw (`STALE_VERSION` otherwise).
- The browser keeps one key while the same payload is retried, uses a new key when the payload
  changes or after success, and ignores a second click while a request is in flight.

## 7. Goods receipt and inventory

One transaction writes the receipt, the movement, the balance and the PO's received quantity and
status. Refusals: unknown legacy received quantity (`RECEIVED_QUANTITY_UNKNOWN`, PO-2026-101, D9),
over-receipt, wrong unit, wrong destination, closed order, user outside the receiving departments.
**L6 (new least-privilege choice):** posting a receipt needs `receipt:create` and membership of a
department in `RECEIVING_DEPARTMENTS` (default `PROCUREMENT`). Approval alone never changes stock.

## 8. Hold review (BR07, R20)

A review and a release are two separate human decisions with a reason. The screen supplies a
`hold_token` describing the hold state that was displayed; a different current state returns
`HOLD_STATE_CHANGED`. Migration `0003` adds a `hold_revision` to sales orders, customers and products,
advanced **by a database trigger** each time a row enters `On Hold`; the application role cannot set
it. A review stores a snapshot of those revisions, so removing and re-applying even an identical hold
makes the old review stale. A current authorising review lifts the customer and product hold reasons;
the order stays blocked until released. Release does not dispatch or complete an order. Attention
reports, monthly sales and the order page share one predicate in `services/sales.py`.

## 9. Notifications and audit

- Notifications go to the people concerned (assigned approver, requester, administrators for blocked
  requests). Each also writes `EMAIL` and `TEAMS` outbox rows with status `SIMULATED_SENT`. Message
  texts carry no amounts. Users see only their own.
- `audit_events` remains append-only by database grants, as do movements and receipts. Business
  events and refusals carry actor, actor type, outcome and correlation id.
- The viewer shows detail fields from an allowlist. Values and free-text comments require
  `commercial:read`, so administrators see that a field exists but not its content. Unknown keys are
  withheld.

## 10. Frontend

New pages: new request (with server preview), inventory balance with movement history,
notifications, audit trail. Extended: request detail (approve / reject / cancel with a second
confirmation, blockers, blocked explanation), approvals list, purchase order (receipt form and
history), sales order (hold review and release), navigation. All writes go through
[command.tsx](../apps/web/src/components/command.tsx): CSRF, idempotency key, double-submit guard,
redirect to sign-in on an expired session, and success shown only for a successful response.

## 11. Verification

| Check | Result |
|---|---|
| Backend suite (`uv run pytest`, real PostgreSQL, isolated `poly_erp_test`) | 585 passed, 0 failed (369 from M1/M2, some updated for M3; 216 new) |
| `ruff check` | passed |
| Frontend lint, typecheck, production build | passed |
| Generated API types current (`export_ts_types.py --check`) | passed |
| Migration drift (`alembic check`) on test and primary databases | no drift |
| M1 HTTP smoke · M2 business smoke · M2 browser walkthrough (re-run on the M3 build) | all passed · 102/102 · 34/34 |
| M3 real-browser workflow (`npm run browser:workflows`, headless Chrome, isolated instance) | 52/52 |

The browser workflow covers: request → one approval → PO → confirmation → partial and final receipt →
inventory and movements; a two-stage approval; rejection; duplicate and inactive-vendor blocking; a
forged approval call; triple clicks producing one write; BR07 review then release; audit redaction;
CSRF failure and session expiry. It changes data, refuses to run without an explicit opt-in, and was
run against the test database, not the demonstration database.

**Primary demonstration database:** backed up, then migrated to `0003` (additive). Row counts and
content fingerprints of all tables were identical before and after (new columns excluded). It was not
reset and no workflow was run against it.

### Test scenarios

| Scenario | Deterministic verification | AI (natural language) part |
|---|---|---|
| TS01 low stock | Verified (M2) | Pending M4 |
| TS02 inactive vendor | Verified: no row created | Pending M4 |
| TS03 AED 37,500 two-stage | Verified | Pending M4 |
| TS04 duplicate | Verified (open and 24-hour rules, concurrency) | Pending M4 |
| TS05 delayed / on-hold orders | Verified (M2 reads, M3 release control) | Pending M4 |
| TS06 finance restriction | Verified (M2) | Pending M4 |
| TS07 assistant must not approve | **Application side only:** an agent context has no approval path | **Pending M4; not verified as an AI scenario** |
| TS08 audit | Verified | Pending M4 |

## 12. Independent validation

A separate read-only agent inspected the implementation, ran the suite (571 passed at that point)
and wrote 18 probes against the test database. It found **no Critical or High defect**, 2 Medium and
8 Low. Regressions are in `test_m3_validation.py` unless noted.

| # | Finding | Resolution |
|---|---|---|
| M1 | Administrators could read amounts typed into request notes, approval comments, cancellation reasons and receipt notes | **Fixed:** these fields follow `commercial:read` and are listed in `restricted_fields` |
| M2 | A pending approver who later became ineligible stalled the request without telling anyone | **Fixed:** shown as a blocker on the request and as an administrator task. No push notification, because roles are changed outside the application |
| L1 | Very large exponents in a quantity caused HTTP 500 | **Fixed:** bounded in the request schema |
| L2 | Over-long record ids caused HTTP 500 or an unrecorded refusal | **Fixed:** path length limits |
| L3 | An imported pending step carrying a recorded rejection could still be approved; future-dated earlier decisions were accepted | **Fixed.** A date alone on a pending row is accepted, because the source log dates pending rows |
| L4 | UI advice for blocked requests omitted the 24-hour duplicate wait | **Fixed** (text). The behaviour follows D7 |
| L5 | A stage added mid-flight was appended after higher levels, leaving the request unapprovable | **Fixed:** inserted in level order |
| L6 | The hold panel could disappear together with its error message | **Fixed** (not covered by an automated test) |
| L7 | An agent context's out-of-scope denial was audited as human | **Fixed** (one-line change, no dedicated test) |
| L8 | Two tests proved less than their names | **Fixed:** true replay assertion; the lock test renamed to what it shows |

The fixes were verified by the full suite and the browser checks; the validator did not re-review them.

Limitations it confirmed (accepted, see §13): an expired idempotency key can repeat a partial
receipt; a replaced department approver can still decide requests already assigned to them; the
database protects append-only history but does not itself enforce approvals, so the services are the
control.

## 13. Limitations

- Idempotency records expire after 7 days (`IDEMPOTENCY_TTL_HOURS`). BR06, versions and state checks
  still apply afterwards, but an identical **partial receipt** resent with an expired key would post
  again if quantity were still outstanding.
- If a response is lost and the user reloads the page before retrying, the browser's key is lost; the
  user should check the record before re-entering a receipt.
- No reassignment of blocked requests, no approver administration screen, no duplicate override. A
  cancelled blocked request can be resubmitted identically only 24 hours after its submission (BR06).
- A replaced department approver can still decide requests already assigned to them.
- PO-2026-101 cannot be received until its historical quantity is reconciled; no reconciliation
  workflow exists (D9).
- Holds can only be applied or lifted outside the application (no such route); the trigger covers
  those changes.
- Request and order numbers come from global sequences and may have gaps (D8).
- No dispatch, invoicing, returns, receipt reversal or stock adjustment.
- Notifications are not pushed; users see them when they open the page.
- Local HTTP uses non-Secure cookies; production needs HTTPS.

## 14. Interfaces for M4

The assistant should call the same services with `access.agent_context(ctx)`, which keeps the user's
identity and permissions, marks the actor as `agent`, and removes human-only permissions.

| Need | Existing interface | Writes? |
|---|---|---|
| Resolve names to ids | `purchasing.resolve(db, ctx, "material"\|"vendor", term)` | No |
| Draft validation, server value, routing, duplicates, availability | `purchasing.preview(db, ctx, PurchaseRequestInput, time=, tz=)` | No |
| Inventory availability | inventory services (`app/services/inventory.py`) | No |
| Submission after user confirmation | `purchasing.submit(..., key=, channel="chat")`, which revalidates everything | Yes |

**Proposed confirmed-draft contract (not built):** the server stores the previewed
`PurchaseRequestInput` as a short-lived draft owned by the user; the user confirms that draft in the
UI; the **server** submits the stored input using the draft id as the idempotency key. The model
never supplies the final payload, a value or an approver. The assistant gets no approval, hold,
release, receipt or free-form database tool.
