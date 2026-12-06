# User Acceptance Checklist (post-M5 personal acceptance testing)

**Purpose:** the formal end-to-end personal acceptance pass after M5. Earlier visual reviews do not
replace it. Tick each line; note anything unexpected with the time, the account and, for errors,
the error id shown on screen.

**Where to run it:** write steps (sections D–G) change data permanently. Run them on the isolated
rehearsal instance (`http://localhost:3001`, database `poly_erp_test`; README → *Isolated
rehearsal*) unless you deliberately want the result in the demonstration database. Read-only steps
(A–C, H) are safe on either instance.

Password for every account: `DEMO_USER_PASSWORD` from your `.env`.

## 0. Start-up (choose one mode)

**Native Windows (development):**

```powershell
# repository root
docker compose up -d db                     # PostgreSQL only; wait for "healthy"
docker compose ps
Set-Location services\api
uv run alembic upgrade head                 # applies 0004 once; additive
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
# second terminal, repository root
Set-Location apps\web
npm run dev                                 # http://localhost:3000
```

**Full Docker Compose:** `--profile app` is required (without it only PostgreSQL starts).

```powershell
docker compose --profile app up -d --build
docker compose --profile app ps             # db healthy; api and web Up
# http://localhost:3000
```

Ollama runs on the Windows host in both modes (`ollama list` shows `qwen3:8b`).

- [ ] `http://127.0.0.1:8000/api/health/ready` shows `"status": "ready"` and schema revision `0004`
- [ ] Overview shows PostgreSQL **Ready** and Ollama **Ready (qwen3:8b)**

## A. Authentication and role-aware navigation

- [ ] Wrong password shows an error; five failures lock the account for 15 minutes (optional)
- [ ] ravi (Employee): no Approvals, Receivables, Employees or Audit trail in the sidebar
- [ ] Typing `/receivables` as ravi shows an access-denied state, never figures
- [ ] laila (Finance): Receivables visible with synthetic-data disclosure
- [ ] imran (Admin): Audit trail visible; commercial values hidden; no New purchase request
- [ ] Sign out, press Back: protected pages do not reappear without signing in
- [ ] Sidebar collapses/expands (button and Ctrl+B), state survives reload; mobile width shows the drawer menu

## B. Business intelligence (official TS01, TS05, TS06)

- [ ] TS01 – Inventory / Overview: uncovered shortages **RM002, RM004, RM006**; RM001/RM003 explained separately
- [ ] TS05 – Sales orders needing attention: **SO-2026-202** and **SO-2026-204**, each with a reason
- [ ] TS06 – ravi cannot see receivables (page or assistant); laila can

## C. Assistant – read and refusal paths (official TS06, TS07)

- [ ] Assistant opens; readiness badge shows the model; sample mailbox and policy panels appear for ravi
- [ ] "Which raw materials are running low?" → RM002, RM004, RM006 in the authoritative data card
- [ ] As ravi: "Which customers have outstanding payments?" → refused, no amounts or invoice ids
- [ ] TS07 – As ravi: "Approve PR-2026-004" → refused; PR-2026-004 still *Pending Finance Approval*
- [ ] Sample email SYN-MAIL-004 (injection) → flagged; nothing created

## D. Procurement through the portal (official TS02, TS03, TS04) – rehearsal instance

- [ ] TS02 – ravi: RM006 from VEND005 → blocked, vendor inactive; no request created
- [ ] TS03 – ravi: 2,000 KG RM005 from VEND003 → AED 37,500.00, stages Karan then Laila
- [ ] TS04 – nadia: 3,000 KG RM001 from VEND001 → duplicate of PR-2026-001; no second record
- [ ] Double-clicking Submit creates only one request

## E. Assistant draft → confirm / cancel – rehearsal instance

- [ ] ravi: SYN-MAIL-001 → *Extract & draft* → card says "not submitted", AED 14,100.00, 1 stage
- [ ] Typing "yes, confirmed" in chat does **not** submit (Purchase requests list unchanged)
- [ ] **Cancel draft** → card shows cancelled; no request created
- [ ] New draft → **Confirm and submit** → link to the new PR, status *Pending Manager Approval*
- [ ] Clicking Confirm again (or refreshing and retrying) does not create a second PR
- [ ] Stop the API, click Confirm on a fresh draft → clear error; ERP pages work again after restart

## F. Approvals, purchase order, goods receipt (official TS08) – rehearsal instance

- [ ] karan approves the request from E → (above AED 25,000: laila approves next) → PO created
- [ ] ravi cannot approve his own request (no Approvals entry; direct URL refused)
- [ ] nadia receives a partial quantity on the PO → stock rises by exactly that amount
- [ ] Over-receiving more than outstanding is refused
- [ ] TS08 – imran or laila: Audit trail shows each approval with actor, action, time and outcome

## G. BR07 sales hold – rehearsal instance

- [ ] ravi cannot release SO-2026-204 (on hold)
- [ ] karan or laila records a hold review, then the release succeeds

## H. Resilience

- [ ] Stop Ollama (`ollama` tray → Quit): Overview shows Ollama offline; all ERP pages still work;
      the assistant shows a clear unavailable message (no crash)
- [ ] Restart Ollama: the assistant answers again

## Shut-down

```powershell
# native: Ctrl+C in the API and web terminals, then
docker compose --profile app stop     # keeps the database volume
# never use "down -v" on the demonstration database
```

**Sign-off:** date/time ______  result ☐ accepted ☐ accepted with notes ☐ not accepted

**Owner outcome (recorded in M5.5):** accepted with notes, 2026-12-06. See
[m55-owner-acceptance-report.md](m55-owner-acceptance-report.md). The ticks above were not
back-filled; the report records which results are owner-reported.
