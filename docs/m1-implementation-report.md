# M1 Implementation Report — Project Foundation

**Date:** 2026-12-05 · **Branch:** `main` (no commits; nothing pushed) · **Scope:** M1 only.

## 1. Result

| Definition of done | Status | Evidence |
|---|---|---|
| Docker PostgreSQL starts | ✅ | `postgres:16.16-alpine`, healthy, `127.0.0.1:5433` |
| Migrations run on an empty database | ✅ | `test_fresh_migration_from_empty_database`, downgrade/upgrade round trip through `0002`, `alembic check` (no drift) |
| Workbook imports; source counts match | ✅ | 5/5/5/6/10/6/4/3/4/3/5, checked against an independent openpyxl count |
| Rerun creates no duplicates and keeps app changes | ✅ | `test_rerun_is_idempotent`, `test_rerun_preserves_application_changes`; native and container reruns inserted 0 rows |
| Schema supports future workflows | ✅ | 25 tables (§3) |
| All six demo users authenticate | ✅ | pytest (6 parametrised cases) + HTTP smoke through Next.js |
| Protected endpoints enforce authentication | ✅ | 401 without, or with a forged/revoked session |
| Frontend talks to the real backend | ✅ | `/api/*` rewrite → FastAPI; server components forward cookies |
| Authenticated shell works | ✅ | Smoke: shell shows the right user and role; employee nav hides finance items |
| Foundation tests pass | ✅ | **125 passed** |
| Frontend lint, typecheck, build | ✅ | All clean |
| Reproducible setup | ✅ | README steps run in Windows PowerShell 5.1; full Compose stack built and smoke-tested |
| Original files unchanged | ✅ | SHA-256 matches the preflight baseline |
| Secrets and assessment files excluded from Git | ✅ | `git check-ignore`; trackable file list reviewed |
| Independent validation | ✅ | 1 major + 10 minor findings, all resolved and retested (§8) |

## 2. Decisions applied

- **D1–D4** are recorded as approved in [risks-and-assumptions.md](risks-and-assumptions.md) §3, with the clarifications.
- **Sessions instead of JWT.** Login creates an opaque random token and stores only its SHA-256 digest in `user_sessions`. The account, the employee and the role are re-read from the database on every request, so deactivating an account or changing a role takes effect on the next request (the M0 brief asked that there be no stale privileges).
- **Two database roles.** `pp_owner` owns the schema and runs migrations, the importer and the reset. `pp_app` is the API's runtime role: SELECT/INSERT/UPDATE on business tables; SELECT/INSERT only on `audit_events`, `inventory_movements` and `goods_receipts`; DELETE only on `user_sessions` and `idempotency_records`; no TRUNCATE or DDL anywhere. Business rows are never deleted at runtime.
- **DB backstop for BR06.** A partial unique index on open requests `(requester, vendor, material, quantity)` blocks concurrent identical open requests at the database level. The 24-hour rule remains service logic (M3).
- **Imported history is not re-validated.** PR-2026-003 (inactive vendor) is imported as-is. `submitted_at` and `unit_cost_aed` stay NULL for source PRs (unknown in the source). A CHECK requires both for application-created PRs.
- **Approval policies are data, parsed from the source.** The importer reads the AED amounts from the BR01–BR03 `Condition` text, checks that the three rules agree, and writes three rows (`threshold_exclusive_aed` 0 / 25,000 / 100,000). Inconsistent rule text stops the import.
- **Operational tasks table not created.** Tasks will be derived from data (M0 I-16). Adding a table later is non-destructive.
- **`app/agents/` not created yet.** Empty abstractions were avoided; it arrives in M4.
- **shadcn/ui not installed.** The M1 shell needs only a few Tailwind components. It will be added in M2 if tables or forms justify it.
- **Next.js 16.5 with Cache Components (the version's default).** The session read happens in a server component behind `<Suspense>`, as the bundled documentation prescribes. `src/proxy.ts` (formerly "middleware") only redirects requests without a cookie; the real check is the backend call.

## 3. Database

25 tables, 2 business number sequences, two hand-reviewed Alembic migrations:
- `0001`: initial schema, sequences and runtime-role grants.
- `0002` (from the validation): 14 foreign-key indexes, `user_accounts.last_failed_login_at`, the `received_status_consistent` CHECK, and `REVOKE TEMPORARY` from `pp_app`.

- **Required entities:** `customers`, `vendors`, `products`, `raw_materials`, `purchase_orders`, `sales_orders`, `inventory_balances`, `employees`.
- **Supporting:** `departments`, `department_approvers`, `user_accounts`, `user_sessions`, `approval_policies`, `purchase_requests`, `approval_steps`, `goods_receipts`, `inventory_movements`, `production_orders`, `customer_invoices`, `documents`, `document_chunks`, `notifications`, `outbound_messages`, `audit_events`, `idempotency_records`.

Autogenerate missed the standalone sequences, the grants and (in `0002`) a CHECK on an existing table. All were added by hand.

Key constraints:
- **Polymorphic inventory.** Exactly one of `material_id` and `sku`, consistent with `item_type`. Two separate partial unique indexes enforce one row per material/warehouse and per SKU/warehouse.
- **Uniqueness.** `UNIQUE(purchase_request_id)` on POs. `requires_pr` CHECK for non-source POs. `UNIQUE(pr_id, sequence)` on approval steps.
- **Value checks.** Positive quantities, non-negative balances and prices. Status enumerations. Received quantity ≤ ordered quantity, and its basis must be consistent with it.
- **Ledger and integrity.** One opening balance per inventory row. A goods-receipt movement must link to a receipt. `starts_with(password_hash, '$argon2')`.
- **Types.** Money is `numeric(14,2)`, unit prices `numeric(14,4)`, quantities `numeric(14,3)`, with no floating point anywhere. Timestamps are `timestamptz` in UTC. Source dates are `date`. The business time zone is Asia/Dubai (documented assumption).

## 4. Importer and supplements

`uv run python -m seed all`. Reader in `seed/workbook.py`, loader in `seed/importer.py`, supplements in `seed/synthetic.py`.

| Source sheet | Workbook rows | DB rows (`source_workbook`) |
|---|---:|---:|
| Customers / Vendors / Products | 5 / 5 / 5 | 5 / 5 / 5 |
| Raw_Materials / Inventory / Employees | 6 / 10 / 6 | 6 / 10 / 6 |
| Purchase_Requests / Purchase_Orders | 4 / 3 | 4 / 3 |
| Sales_Orders / Production_Orders / Approval_Log | 4 / 3 / 5 | 4 / 3 / 5 (as `approval_steps`) |

| Derived / supplementary rows | Count | `record_source` |
|---|---:|---|
| departments | 5 | derived_from_source |
| approval_policies | 3 | derived_from_source |
| inventory_movements (opening balances, dated 2026-12-02) | 10 | derived_from_source |
| department_approvers | 5 (Procurement derived; 4 fallback rows synthetic) | mixed, per row |
| user_accounts | 6 | synthetic_supplement |
| customer_invoices | 6 | synthetic_supplement |
| documents / document_chunks | 4 / 14 | synthetic_supplement |
| sample email files (not in DB; for the M4 mailbox adapter) | 4 | labelled in each file |

Safeguards:
- **No silent changes.** A single transaction protected by an advisory lock. Insert-if-missing by natural key. Existing rows are never updated; differences are reported as "preserved".
- **Validation.** Exact headers, no data outside the expected columns, required values, enumerations, decimal scale, relationships, product-customer resolution by name (fails if unresolved or ambiguous), inventory item/type/name/unit, and sales-order arithmetic.
- **History kept as recorded.** PO-2026-101's received quantity is NULL with basis `not_recorded_in_source`. Historical receipts are not replayed. The PR and PO sequences continue at PR-2026-005 and PO-2026-104.
- **Synthetic data does not interfere with acceptance scenarios.** No PRs, POs or SOs are added, and there is no senior approver.
- **Destructive reset is separate.** `python -m seed reset --confirm-destroy <dbname>`, which refuses production.

## 5. Authentication and permissions

Endpoints: `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`, `GET /api/health`, `GET /api/health/ready`.

Controls:
- **Passwords.** Argon2id with a unique salt per account. Every login attempt performs one Argon2 verification (a dummy hash for unknown usernames, and also for locked accounts), and every failure returns the same generic error. Five failures within 15 minutes lock the account for 15 minutes; older failures expire.
- **Session fixation.** A successful login revokes the session the browser presented.
- **Runtime role guard.** The API refuses to start if its database role could modify the append-only tables (for example, if `DATABASE_URL` used the owner role).
- **Production mode.** `APP_ENV=production` disables `/api/docs` and `/api/openapi.json`, and readiness returns no internal details.
- **Demo passwords.** No password is committed. `DEMO_USER_PASSWORD` is required, at least 12 characters, and not a known placeholder. `python -m seed rotate-demo-passwords` re-hashes the synthetic accounts and revokes their sessions.
- **Session cookie.** httpOnly, SameSite=Lax, and Secure when `SESSION_COOKIE_SECURE=true`. Sessions expire after 8 h absolute or 2 h idle.
- **CSRF.** Every authenticated state-changing request needs the synchronizer token. An Origin / `Sec-Fetch-Site` guard covers all POST/PUT/PATCH/DELETE requests, including login.
- **Audit.** Logins, logouts, CSRF rejections and permission denials are recorded with correlation IDs. Passwords and tokens are never logged.

`app/core/permissions.py` maps roles to permissions. `require_permission()` denies with 403 and writes an audit event. ADMIN has no `pr:create`, `approval:decide`, `finance:read` or `so:hold_review`. `SENIOR_APPROVER` can be represented but is absent from the default data (it is exercised in an isolated test fixture).

## 6. Frontend

Login page, authenticated layout (sidebar, header, current user, logout), role-aware navigation (planned pages show "Soon"), overview with live identity, permissions and system status, loading/error/not-found states. No fake authentication: every authenticated render calls `/api/auth/me` with the browser's cookies.

## 7. Verification

| Check | Type | Result |
|---|---|---|
| `uv run pytest` (services/api) | Automated | **125 passed**: migrations 13, constraints 22, importer 36, auth 28, infrastructure 8, hardening 18 |
| `uv run ruff check .`, `uv run alembic check` | Automated | clean; no drift |
| `npm run lint`, `npm run typecheck`, `npm run build` | Automated | clean; `/` partially prerendered, `/login` static |
| `node scripts/smoke.mjs` against a native API and `next start` | Automated integration | 22/22 (rerun after the validation fixes, with the rotated demo password) |
| Same smoke test against the full Docker Compose stack | Automated integration | 22/22 (images rebuilt after the validation fixes; startup guard passed as `pp_app`) |
| README commands in Windows PowerShell 5.1 | Manual | verify-source-files, uv sync, alembic, seed, pytest: OK |
| Proxy matcher: `/login-x`, `/apix` redirect; `/login`, `/api/health` pass through | Manual | 307 / 307 / 200 / 200 |
| Container → host Ollama (`host.docker.internal`) | Manual | `/api/health/ready` reports reachable, `qwen3:8b` installed |
| Playwright browser test | **Not executed** | Optional. Replaced by the HTTP smoke test, which drives the real Next.js server. No visual or browser-JavaScript check was automated |

## 8. Independent validation

A separate read-only validator agent reviewed the code, schema, importer, auth, frontend and docs against the brief. Every finding below was checked before fixing. Each fix has a regression test unless marked otherwise.

| ID | Finding | Resolution | Evidence |
|---|---|---|---|
| MAJOR-1 | A real demo password was committed in `.env.example` and the README | Removed from both. The value is now required, validated (length, known placeholders) and chosen locally. A new `rotate-demo-passwords` command re-hashed the 6 accounts on `poly_erp` with a new random local value | `test_unsafe_demo_passwords_rejected`, `test_rotate_demo_passwords`; smoke 22/22 with the new value |
| MINOR-2 | Nothing stopped the API from running as the owner role, which would defeat the DB-enforced append-only audit | Startup guard (`app/core/db_guard.py`) | `test_runtime_role_passes_startup_guard`, `test_owner_role_is_refused_by_startup_guard` |
| MINOR-3 | Cells to the right of the expected columns were silently ignored | Now rejected | `test_data_outside_expected_columns_rejected` |
| MINOR-4 | Approval thresholds were hard-coded, not read from BR01–BR03 | Parsed from the rule text, with consistency checks | `test_thresholds_parsed_from_rule_text`, `test_inconsistent_threshold_rules_rejected` (4), `test_approval_policies_match_parsed_rules` |
| MINOR-5 | A locked account answered faster than a wrong password (timing signal) | Argon2 verification always runs first | Code review; no timing test (not reliable in CI) |
| MINOR-6 | Re-login kept the old session; the failure counter never expired | Presented session revoked; failures expire after the window | `test_new_login_revokes_the_presented_session`, `test_old_failures_expire_after_the_lockout_window` |
| MINOR-7 | Logout redirected to /login even if the server did not revoke the session | Redirects only on 204/401, otherwise shows an error | Lint/typecheck/build; smoke logout checks (no browser test) |
| MINOR-8 | Proxy matcher excluded any path starting with `login`/`api` | Exact-segment matcher | Manual: §7 |
| MINOR-9 | Missing FK indexes; `TEMPORARY` granted to `pp_app`; a Received application PO could have a partial quantity | Migration `0002` | `test_runtime_role_cannot_create_temporary_tables`, received-status assertions in `test_application_po_requires_unique_purchase_request`, `alembic check` |
| MINOR-10 | README §13 did not say which directory to start from | Fixed; README also documents the demo-password rules, rotation and `0002` | Manual review |
| MINOR-11 | API docs and readiness internals exposed in production | Disabled / reduced when `APP_ENV=production` | Code review (no production-mode test) |

Residual items the validator raised that are **not defects in M1** (carried to M2+ in §10): per-page authorisation, grants for future tables, year handling in number sequences, the PO-2026-101 outstanding rule, advancing imported in-flight approvals, the open-duplicate index blocking indefinitely, ADMIN's `pr:read_all`/`audit:read_all` scope, and optimistic-locking `version` maintenance.

## 9. Defects found and fixed during M1

1. The Argon2 CHECK was stored as `LIKE '$argon2%%'` (percent-escaping), so it was replaced with `starts_with()`.
2. `config.py` assumed the repository layout and crashed inside the API container. Found by the Compose smoke test and fixed.
3. Four test-side bugs (helper misuse, a column-type query, an openpyxl `None` write, an assumed count) were corrected without weakening any assertion.
4. A preflight query accidentally consumed PR sequence value 5 on the demo database. The sequence was restored to 4 (the next PR is PR-2026-005; re-checked at the end of M1).
5. Migration `0002`'s downgrade dropped the CHECK under a double-prefixed name. Found by the round-trip test and fixed with `op.f()`.
6. The validation findings in §8.

## 10. Remaining work and risks

- M2 to M6 scope unchanged. BR07 is now P0 at the API level (M3).
- Imported pending PRs have snapshotted steps only for the stages recorded in Approval_Log, which happens to cover every stage the policy requires for the four source PRs. The M3 engine must still decide how imported in-flight requests advance.
- Cookies are not `Secure` in local HTTP development; production needs HTTPS and `SESSION_COOKIE_SECURE=true`.
- Model reliability risks R14–R17 remain open until M4.
- **M2 must** call `getCurrentUser()` (now deduplicated with React `cache()`) or a backend permission check in every page and server action, not rely on the layout; and grant `pp_app` privileges in every migration that adds a table (the startup guard checks only the append-only tables).
- **M3 must decide:** how imported in-flight PRs advance; when an open duplicate stops blocking (the partial unique index blocks until the PR leaves an open status); whether ADMIN keeps `pr:read_all` and `audit:read_all`; year rollover for `PR-2026-nnn` numbering; maintaining `version` and `updated_at` in raw SQL.
