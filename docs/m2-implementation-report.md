# M2 Implementation Report — Enterprise Business Application (read side)

**Date:** 2026-12-05 · **Scope:** brief "M1 Approval and M2 — Enterprise Business Application".
**Not in M2 (by instruction):** purchase-request creation, approval decisions, PO generation,
goods receipts, hold release, LangGraph, AI chat, Microsoft adapters. None of these exist in the code.

## 1. Result

| Area | Status | Evidence |
|---|---|---|
| Role/resource authorisation on every business endpoint | Implemented and verified | `test_m2_authorization.py` (role × endpoint matrix, scope, audit, field filtering) |
| Shared deterministic reporting services (reusable as M4 tools) | Implemented and verified | `app/services/{inventory,procurement,sales,finance,reports}.py`; tests call services and HTTP |
| Inventory and reorder classification (BR05 / D1, TS01) | Implemented and verified | `test_m2_inventory.py`, including an independent SQL recomputation |
| Sales-order exceptions (TS05) and PO intelligence | Implemented and verified | `test_m2_orders.py` with pinned and advanced clocks |
| BR07 hold — read side | Implemented and verified (read only) | No release endpoint exists; review requirement displayed. Release block + review API = M3 |
| Monthly sales (order intake) | Implemented and verified | `test_m2_reports.py` |
| Receivables, Finance only (TS06) | Implemented and verified | `test_m2_reports.py`, `test_m2_authorization.py`, smoke + browser |
| Derived operational tasks (role-scoped, not stored) | Implemented and verified | `test_m2_reports.py` |
| Portal pages for every entity + reports | Implemented and verified | lint/typecheck/build, HTTP smoke (102), real-browser walkthrough (34) |
| API ↔ frontend type contract | Implemented and verified | `scripts/export_ts_types.py`, `test_m2_contract.py` |

No database migration was needed: `alembic check` reports no drift; M2 is read-only over the M1 schema.

## 2. API endpoints

All are `GET`, under `/api`, need an authenticated session, and return `Cache-Control: no-store`
and `Vary: Cookie`. Lists return `Page[T]` = `{items, total, limit (1–200), offset, restricted_fields}`.
Decimals are JSON strings. Errors use the M1 envelope (`401`, `403 PERMISSION_DENIED`, `404 NOT_FOUND`, `422`).
The router ([business.py](../services/api/app/api/routes/business.py)) is thin. Each service checks
its own permission (`access.require`), so an M4 tool that calls the service gets the same checks.

| Endpoint | Service | Permission |
|---|---|---|
| `/customers`, `/customers/{id}` | catalog | `catalog:read`; `payment_terms` and SO values need `commercial:read`; customer receivables only with `finance:read` |
| `/vendors`, `/vendors/{id}` | catalog | `catalog:read`; PO values need `commercial:read` |
| `/products`, `/products/{sku}` | catalog | `catalog:read`; SO values need `commercial:read` |
| `/raw-materials`, `/raw-materials/{id}` | catalog + inventory | `catalog:read`; `unit_cost_aed` and PO values need `commercial:read` |
| `/employees`, `/employees/{id}` | catalog | `employee:read`; account status (`has_account`, `account_active`) only with `admin:users`; password hashes are never selected |
| `/inventory`, `/inventory/summary`, `/inventory/{id}` | inventory | `inventory:read` |
| `/purchase-requests`, `/purchase-requests/{id}` | procurement | row scope (below); values need `commercial:read`; out of scope → `404`, audited |
| `/approvals/assigned` | procurement | `approval:decide`; read only, lists Pending steps assigned to the caller |
| `/purchase-orders`, `/purchase-orders/{id}` | procurement | `po:read`; values need `commercial:read` |
| `/sales-orders`, `/sales-orders/{id}` | sales | `sales:read`; values need `commercial:read` |
| `/production-orders`, `/production-orders/{id}` | sales | `production:read` |
| `/finance/receivables`, `/finance/invoices`, `/finance/invoices/{id}` | finance | `finance:read` |
| `/reports/overview` | reports | authenticated; each section included only if its permission is held, otherwise listed in `omitted_sections` |
| `/reports/tasks` | reports | authenticated; tasks derived per permission and department |
| `/reports/low-stock` | inventory | `inventory:read` |
| `/reports/pending-purchase-orders` | procurement | `po:read` |
| `/reports/orders-requiring-attention` | sales | `sales:read` |
| `/reports/monthly-sales?month=YYYY-MM` | sales | `sales:read` **and** `commercial:read` |
| `/reports/production-status` | sales | `production:read` |

**Purchase-request row scope** (`procurement.pr_scope_clause`): `pr:read_all` (Finance, Admin)
sees all PRs. Everyone else sees their own PRs, plus, when they hold `approval:decide`, PRs with
a step assigned to them, plus PRs from departments they are configured to approve for
(`department_approvers`). The detail response says why the caller can see the PR (`access_basis`).

## 3. Permission matrix (effective, M2 read side)

| Capability | EMPLOYEE | MANAGER | FINANCE | SENIOR_APPROVER | ADMIN |
|---|---|---|---|---|---|
| Catalog, inventory, POs, SOs, production, employee directory | ✓ | ✓ | ✓ | ✓ | ✓ |
| Commercial values (prices, totals, unit costs, order intake) | ✓ | ✓ | ✓ | ✓ | — (fields `null` + listed in `restricted_fields`) |
| Purchase requests | own | own + assigned + department | all | own + assigned | all (values filtered) |
| Assigned approvals list | — | ✓ | ✓ | ✓ | — |
| Receivables / invoices | — | — | ✓ | — | — |
| Hold-review task | — | ✓ | ✓ | — | — |
| Account status in employee directory | — | — | — | — | ✓ |

Decisions D5 and L1–L5 in [risks-and-assumptions.md](risks-and-assumptions.md) record why. Denials
write `authz.permission_denied` audit events. Out-of-scope reads write `authz.resource_out_of_scope`
and return `404`, so callers cannot probe which PR IDs exist.

## 4. Reporting definitions

**Business date.** All "today" logic uses `business_today` from the injectable clock in
**Asia/Dubai**. Tests pin it with `FixedClock`.

**Reorder (BR05, decision D1).**
- A raw material is *below reorder* when its on-hand quantity is strictly below `Raw_Materials.Reorder_Level`. On-hand is summed over warehouses, counting only balances in the material's unit; balances in other units are listed as excluded.
- Inbound cover comes from POs with status Open or Partially Received. Outstanding = ordered − received, in the material's unit.
- If a PO's received quantity is unknown (NULL; PO-2026-101, decision D9) or its unit differs, its outstanding quantity is **unknown**. It is never treated as zero or as the full order.

Each below-reorder material gets one of three classifications; the fourth status is for materials not below reorder:

| Status | Rule |
|---|---|
| `BELOW_REORDER_COVERED_BY_INBOUND` | Known inbound closes the shortfall |
| `BELOW_REORDER_INBOUND_UNCONFIRMED` | Not covered by known inbound and an unknown-quantity PO exists; the remaining shortfall is **indeterminate** (`null`) |
| `BELOW_REORDER_UNCOVERED` | Otherwise; a `partially_covered` flag shows whether known inbound reduces the gap |
| `SUFFICIENT` | On-hand ≥ reorder level |

- `Inventory.Reorder_Level` is shown separately as the *warehouse minimum* and does not trigger BR05.
- **TS01 result (computed, not hardcoded):**
  - Below reorder: RM001, RM002, RM003, RM004, RM006.
  - Uncovered: RM002, RM004, RM006 (the scenario's expected list).
  - RM003 is covered by PO-2026-102.
  - RM001 is unconfirmed because of PO-2026-101.
  - RM005 is sufficient.
- The workbook's wording "based on on-hand quantity" is not reproduced literally by any single threshold column. This is disclosed in the API (`disclosures`) and on the Inventory page.

**Sales-order exceptions (TS05).**
- Each open order gets reasons in three separate categories. The attention level is the most severe category, and the flags `is_blocked`, `is_overdue` and `is_at_risk` are independent.
- Dispatched and Cancelled orders never need attention.

| Category | Reasons |
|---|---|
| BLOCKED | `CUSTOMER_ON_HOLD`, `ORDER_ON_HOLD`, `PRODUCT_ON_HOLD` (each suppressed only if a recorded hold review decided "Released") |
| DELAYED | `OVERDUE_DELIVERY` (requested delivery < business date), `PRODUCTION_BEHIND_SCHEDULE` |
| AT_RISK | `PRODUCTION_TARGET_AFTER_DELIVERY`, `PENDING_INVENTORY`, `NO_FINISHED_GOODS_RECORD`, `FINISHED_GOODS_SHORTFALL` (no Completed MO and the order is not Ready to Dispatch) |

- **TS05 at 2026-12-05:** {SO-2026-202, SO-2026-204}.
  - SO-2026-204 is BLOCKED (customer, order and product on hold).
  - SO-2026-202 is AT_RISK (Pending Inventory).
- SO-2026-203 becomes DELAYED (overdue) from 2026-12-06 Dubai time. The tests advance the clock to prove this.

**BR07 (read side).** `hold.release_available` is always `false` and the API carries a note that an authorised review is required. There is no endpoint that changes a sales order. The release block and the review API are M3.

**Purchase orders.**
- *Pending* = Open or Partially Received.
- *Overdue* = pending and the expected delivery is before the business date.
- *Unknown outstanding* = received quantity NULL. These POs are flagged, and receipts for them are blocked in M3 (decision D9).

**Monthly sales = order intake.**
- Sales orders are grouped by order date within the calendar month (business time zone).
- Gross intake excludes Cancelled orders. Value on hold (order or customer on hold) is reported separately, together with intake excluding on-hold.
- The response includes the previous month, a breakdown by status and disclosures. It is labelled "not revenue": invoices are synthetic and not linked to orders.
- An invalid `month` returns `422`.

**Receivables (TS06).**
- Outstanding = amount − paid. Void invoices are excluded.
- Days overdue are counted from the due date to the business date, with aging buckets current / 1–30 / 31–60 / 61–90 / 90+.
- Rows are per customer, with provenance (`record_source`) and the disclosure "Supplemental demonstration data …".
- Finance totals at 2026-12-05: outstanding **AED 15,390.00**, overdue **AED 10,350.00**.

**Operational tasks.** Tasks are derived on each request; nothing is stored, so a task disappears when its source record changes.

| Task type | Who gets it |
|---|---|
| `APPROVAL_DECISION` | The assigned approver |
| `MY_REQUEST_IN_PROGRESS` | The requester |
| `REPLENISH_MATERIAL`, `CONFIRM_INBOUND_QUANTITY`, `EXPEDITE_PURCHASE_ORDER` | Procurement department (and managers approving for it) |
| `HOLD_REVIEW` | `so:hold_review` |
| `ORDER_FOLLOW_UP` | Sales department |
| `PRODUCTION_FOLLOW_UP` | Production department |
| `COLLECT_OVERDUE_RECEIVABLE` | `finance:read` |
| `RESOLVE_BLOCKED_APPROVAL` | `admin:approval_config` |

Approval tasks for imported in-flight requests say that the history and the approver's eligibility are re-validated before any decision (decision D6, M3).

## 5. Synthetic data disclosures

- Receivables (6 invoices `INV-SYN-*`), the demo logins and the fallback-scope test fixture are synthetic.
- The API returns `provenance` and `disclosures`. The pages show "Supplemental demonstration data" wherever receivables appear.
- Workbook rows keep their original IDs and `record_source`.

## 6. Frontend

- **Pages** under `apps/web/src/app/(app)/`:
  - Overview
  - Inventory
  - Raw materials (list, detail)
  - Products (list, detail)
  - Customers (list, detail)
  - Vendors (list, detail)
  - Purchase requests (list, detail)
  - Approvals (read only)
  - Purchase orders (list, detail)
  - Sales orders (list, detail)
  - Production orders
  - Employees
  - Receivables
- **Server-side data access:**
  - Every page fetches on the server with the caller's cookie (`lib/server-api.ts` `apiGet`, `no-store`). Request data is read inside `<Suspense>`, and the static shell holds no business data. A grep of `.next/` for business strings found nothing.
  - A denied API call renders "You do not have access to this information". An out-of-scope PR renders "Not found".
  - Navigation hides links the role cannot use. This is cosmetic: the backend is the boundary, and typed URLs are denied by the server (shown in the browser test).
- **Sessions:** sign-in and sign-out use full-page navigation (`location.replace`), so no client router cache crosses sessions. The browser test proves that pressing back after sign-out shows no protected data.
- **Values:** decimals arrive as strings and are formatted without floating-point conversion. Filters are GET forms (`next/form`), so URLs can be shared and filters work without JavaScript.
- **Types:** API types are generated from OpenAPI (`api-types.gen.ts`). `test_m2_contract.py` fails when the generated file is out of date.

## 7. Verification

| Check | Result |
|---|---|
| Backend pytest (real PostgreSQL, `poly_erp_test`) | **369 passed**, 0 failed, 0 skipped (125 from M1 + 244 new), final rerun after the validation fixes |
| `ruff check`, `alembic check`, `export_ts_types.py --check` | clean; no model drift; generated types current |
| Web lint, typecheck, production build | clean; all protected routes partial-prerendered with a data-free shell |
| `npm run smoke` (M1 HTTP smoke) | 22/22 |
| `npm run smoke:business` (HTTP smoke, **not a browser test**) | 102/102: every page for 4 roles, `no-store`, TS01/TS05/TS06 values, PR scope, admin field filtering |
| `npm run browser` (**real headless Chrome**, CDP) | 34/34: login form, hydration, client navigation, typed-URL denial, sign-out + back, same-tab user switch, 4 roles, no uncaught exceptions |

New test modules:
- `test_m2_authorization.py` (179 tests)
- `test_m2_inventory.py` (18)
- `test_m2_orders.py` (12)
- `test_m2_reports.py` (18)
- `test_m2_contract.py` (1)
- `test_m2_hardening.py` (16, regression tests for the validation findings)

## 8. Independent validation

A separate agent reviewed M2 read-only.
- **Method:** code reading; the full test suite; live HTTP probes of 28 routes for anonymous users and all six demo users; SQL recomputation of TS01, TS05 and TS06; a grep of `.next/` and the repository for business data and secrets.
- **Verified with evidence:**
  - No data leak: finance routes return 403 for every non-finance role.
  - Admin responses carry no commercial values in any route.
  - PR scope returns 404 for other users' requests, and each denial writes an audit row with the matching correlation ID.
  - TS01, TS05 and TS06 match independent recomputation.
  - No secret appears outside `.env`.
- **Findings and resolutions:**

| # | Severity | Finding | Resolution |
|---|---|---|---|
| 1 | Medium | `monthly-sales?month=9999-12` / `0001-01` returned 500 (adjacent-month arithmetic overflowed) | `parse_month` accepts years 2000–2100 only → 422; tests for out-of-range and boundary months |
| 2 | Low | `offset=99999999999999999999` and a NUL byte in a path ID returned 500 | `offset` capped at 1,000,000; middleware rejects NUL in the path or query with a 422 envelope before any handler runs; tests |
| 3 | Low | `ruff` reported 1 error, and this report claimed clean / 352 tests | Fixed; counts updated from the final rerun |
| 4 | Low | The "no write routes" evidence probed only two hand-picked paths | `test_m2_routes_are_read_only` walks every registered route **and** the served OpenAPI schema: the only non-GET operations are login and logout |
| 5 | Low | Monthly sales ignored product holds and recorded releases, unlike the attention report; a release also hides holds applied later | One shared predicate `sales.hold_reasons` used by both, with tests. Release staleness is latent until M3 writes reviews → risk **R20** |
| 6 | Info | Empty money sums serialised as `"0"` | Money sums start from `Decimal("0.00")`; test |
| 7 | Info | Explanation said "no inventory record" when rows existed in another unit, and did not say why inbound was unconfirmed | The explanation names the excluded rows and each unknown PO's reason |

- **Not verified by the reviewer:**
  - Live TS05 on other dates: the running stack uses the real clock, so this is covered only by the pinned-clock tests.
  - SENIOR_APPROVER: no such account exists, so only the code path was read.
  - The browser walkthrough: run by me, not by the reviewer.

## 9. Defects found and fixed during M2

- **Report truncation:** reports went through paginated list functions and would have stopped at the 200-row page cap. They now use unpaginated evaluation (`evaluate_orders`, direct PO query).
- **Test session expiry:** one test logged in before pinning the clock four days ahead, so its session expired. The test now pins the clock first.
- **Dependency:** the `server-only` import needed a package that is not installed. It was removed rather than adding a dependency.
- **Test harness defects** (smoke and browser scripts; no product changes):
  - The scripts matched text that also appears in static descriptions.
  - `innerText` is affected by CSS text transforms.
  - `textContent` includes the RSC payload.
  - Clicks fired before hydration.
- **Inventory table:** the Explanation column was too narrow. It now has a minimum width.
- **Validation fixes:** items 1–7 in §8.

## 10. Limitations

- **Read side only:**
  - Purchase requests, approvals, POs, receipts and hold release cannot be changed (M3).
  - The Approvals page lists work and does not decide.
- **Browser coverage:** the browser walkthrough covers the main journeys in Chrome only. There is no visual-regression or accessibility audit beyond semantic tables, captions and labels.
- **Monthly sales** is order intake. There is no revenue figure, because invoices are synthetic and not linked to orders.
- **Inventory:**
  - Quantities in units other than the material's unit are excluded, not converted.
  - Finished goods have no reorder rule, so only the warehouse minimum is shown.
- **Scale:** list endpoints paginate (max 200). Reports evaluate all rows in memory, which is fine for the dataset size and would need SQL aggregation at scale.
- **Commit:** the local Git commit for M0/M1 was not made, because no Git identity is configured (see the final report).

## 11. Services ready to become M4 tools

Each function takes `(db, ctx, …)`, enforces its own permission and returns a typed Pydantic model.
Each M4 tool should be a thin wrapper that passes the **end user's** `AuthContext`.

| Proposed tool | Service function | Requirement |
|---|---|---|
| `get_inventory_summary` | `inventory.inventory_summary` | BI-01 |
| `get_low_stock_materials` | `inventory.low_stock_report` | BI-02, TS01 |
| `check_material_availability` | `catalog.get_raw_material` / `inventory.material_positions` | PA-03, PA-06 |
| `list_open_purchase_orders` | `procurement.pending_purchase_orders` | BI-03 |
| `get_outstanding_receivables` | `finance.receivables_report` | BI-04, TS06 |
| `get_sales_summary` | `sales.monthly_sales` | BI-05 |
| `list_orders_requiring_attention` | `sales.orders_requiring_attention` | BI-06, TS05 |
| `get_order_status` | `sales.get_sales_order`, `procurement.get_purchase_order`, `procurement.get_purchase_request`, `sales.get_production_order` | OA-02 |
| `get_production_orders` | `sales.production_status`, `sales.list_production_orders` | OA-01 |
| `get_inventory_shortages` | `inventory.low_stock_report` + `sales.evaluate_orders` (finished-goods reasons) | OA-03 |
| `summarise_pending_tasks` | `reports.derive_tasks` | OA-04 |
| `get_vendor` | `catalog.get_vendor` | PA-02 |
