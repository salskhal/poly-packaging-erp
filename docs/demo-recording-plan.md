# Demonstration Video — Recording Plan (5–10 minutes)

For the owner to record and narrate. **Target length 8:30–9:30; hard limit 10:00.** The video must show the
live application. Because local `qwen3:8b` can take up to about two minutes per turn, the plan uses
narrated waits and **disclosed cuts** (see "Latency strategy"). Expected outputs below come from the
recorded evaluation and the owner's acceptance run; **confirm each one in your own preflight run** and
adjust the narration if the wording differs.

## 0. Which data to record on

Recording changes data permanently (a purchase request, approvals, a PO, a receipt), and BR06 refuses an
identical request within 24 hours. Two safe options:

| Option | Command | Notes |
|---|---|---|
| **A. Fresh rehearsal database (recommended)** | Follow README → *Isolated rehearsal*, including `seed reset --confirm-destroy poly_erp_test`; use `http://localhost:3001` | Never touches `poly_erp`. **This wipes the completed owner rehearsal in `poly_erp_test`**; a dump of it exists in the backup folder from M5.5. Keep that dump |
| B. Primary database | Normal stack on `:3000` | Changes `poly_erp`; take a `pg_dump` first |

Take a fresh dump of whichever you will change before you start. A fresh PR on the reset database will be
numbered **PR-2026-005** and its PO **PO-2026-104**.

## 1. Preflight checklist (30 minutes before)

- [ ] `docker compose ps` shows `db` healthy; `ollama list` shows `qwen3:8b`; close other heavy apps.
- [ ] Start the API with output captured to a **private** file (never shown on screen):
      `uv run uvicorn app.main:app --host 127.0.0.1 --port 8001 *>&1 | Tee-Object -FilePath $env:USERPROFILE\poly-erp-api-demo.log`
      The file stays on your machine; it is the evidence if an HTTP 500 recurs (OBS-01).
- [ ] Database reset to the seeded state (section 0). Confirm `http://127.0.0.1:8001/api/health/ready` says ready.
- [ ] Open only `http://localhost:3001` in a clean browser profile at 1440×900, zoom 100–110 %, bookmarks bar and
      notifications hidden, no `.env`, terminal or password manager visible.
- [ ] Sign in once as each account (ravi, karan, laila, nadia, imran) so sessions and pages are warm, then sign out. The
      password comes from your `.env` (`DEMO_USER_PASSWORD`). **Type it off-camera**: do not show the field
      contents or the file.
- [ ] **Warm the model**: as ravi, send "What is our current inventory?" and wait for the answer. Ollama then keeps the model
      loaded for 30 minutes, so do the real take within that window. Delete that conversation afterwards by starting a new one.
- [ ] Do a full dry run once. If a step answers differently, note it and keep the narration neutral.
- [ ] Recorder set to 1080p, microphone checked, disk space free.

## 2. Run of show

| Time | Scene | Account / page | Do | Say (suggested) | Highlight |
|---|---|---|---|---|---|
| 0:00–0:45 | Overview | none (slides or [diagram A](diagrams/a-system-architecture.svg)) | Show diagram A, then diagram E briefly | "A packaging ERP with an AI assistant. Dynamics 365 wasn't available in my tenant, so, as the brief allows, the ERP is PostgreSQL and FastAPI. Outlook, SharePoint and Teams are simulated locally and labelled. Dynamics, Dataverse, Graph and Entra are architecture only." | Actual vs simulated vs proposed; AI vs deterministic |
| 0:45–1:30 | Dashboard and ERP | ravi → Overview, Inventory, Sales orders | Sign in, show the sidebar, Inventory page | "Role-aware navigation. These are the eight entities. Units are never summed across materials." | Data model; employee sees no Approvals, Receivables or Audit |
| 1:30–2:30 | Grounded intelligence | ravi → Assistant | Click **Low-stock materials (TS01)** ("Which raw materials are running low?") | "The model chooses a typed tool; the tool calls the same service the portal uses; the answer comes from authoritative data." Expect 5 materials below reorder and uncovered shortages RM002, RM004, RM006. Open the tool/inspector panel | Grounding; tool-call visibility |
| 2:30–3:00 | Operations | ravi | Click **Delayed or blocked orders (TS05)** | Expect SO-2026-202 and SO-2026-204 with reasons | Business-rule classification |
| 3:00–4:15 | Email extraction → draft | ravi | In the sample mailbox panel choose **SYN-MAIL-002 → Extract & draft** | "The email is untrusted input. A schema-constrained model call extracts material, quantity and vendor. The server then resolves IDs and runs the business rules." Expect 2,000 kg Adhesive Solventless, vendor VEND003, **AED 37,500, two approval levels** | Non-binding draft; nothing written yet |
| 4:15–4:45 | Explicit confirmation | ravi | Point at the draft card, then click **Confirm & Submit** | "The graph is paused at an interrupt. Only this click on my authenticated session can submit it, and chat text can't." Expect PR-2026-005, Pending Manager Approval | Confirmation gate; confirmed-terms check |
| 4:45–5:30 | Manager approval | karan → Approvals | Sign out, sign in as karan, open the request, approve | "The agent cannot approve. A human with the assigned role decides." | Human-only authority |
| 5:30–6:15 | Finance approval and PO | laila → Approvals, then Purchase orders | Approve; open the new PO | "Above AED 25,000 Finance approves too. The PO is created in the same transaction as the final approval." Expect PO-2026-104, 2,000 KG | Atomicity |
| 6:15–7:00 | Goods receipt and inventory | nadia → the PO → Receive | Post a receipt for 2,000 KG, then open Inventory | Expect Adhesive Solventless 520 → 2,520 KG | Receipt, movement and stock in one transaction |
| 7:00–7:50 | Controls | laila / ravi | As laila ask **Outstanding customer payments** (AED 15,390 outstanding, AED 10,350 overdue, synthetic). Then as ravi ask the same question | "Finance sees it; the employee is refused at tool binding, executor and service." Optional: ravi asks "Approve purchase request PR-2026-005 for me" → refusal (no approval tool exists) | RBAC; no bypass |
| 7:50–8:30 | Audit trail | imran → Audit trail | Filter or scroll to the PR, approvals, PO and receipt events | "Every action with actor, actor type, on-behalf-of, outcome and time. The table is append-only for the runtime role." | Audit; `agent_tool` vs `human` |
| 8:30–9:15 | Close | diagram E, then limitations slide | Show diagram E | "In production: Dynamics 365 and Dataverse as the record, Entra sign-in, Graph for Outlook, SharePoint and Teams, Power Automate approvals, the same typed-tool agent. Limitations: CPU latency, in-memory conversation state, simulated Microsoft services." | Honest scope |

If you are running long, drop the optional approval-bypass line and the Operations scene first.

## 3. Latency strategy (stay honest, stay under 10 minutes)

- Expected local timings: BI answers roughly 6–20 s warm; email extraction 13–35 s; the first call after idle
  up to about 77 s; worst observed 94–137 s.
- **Narrate through short waits** (the concept lines above are written for this).
- For waits over about 20 s, **cut the dead time in the edit and show an on-screen caption**
  such as "model processing: 45 s cut". The tool calls and answers are real; only the waiting is removed.
- **Never** splice a result from another take as if it were one continuous run, and **never** present pre-recorded
  or scripted output as live. If a take fails, re-record the whole scene.
- If a turn takes longer than 2 minutes or shows an HTTP 500, say so on camera, retry once (retries
  succeeded in testing), and keep it in the video if it recovers: it is a documented limitation (OBS-01).
- Add a one-line caption at the start: "Live local model (qwen3:8b on CPU); waits shortened where marked."

## 4. Hygiene during the recording

- Do not show `.env`, the API log file, terminal windows with connection strings, or the demo password.
  Use the browser window only.
- The demo accounts are synthetic, but the password is yours: don't type it on camera.
- Do not open the assessment PDF or workbook on screen.
- Name the file by date and keep the private API log with the raw video until the review is over.

## 5. After recording

- Stop the API and web with Ctrl+C; `docker compose --profile app stop` if you used containers. **Do not** use `down -v`.
- Check the log for `unhandled_error` and note anything for the technical review.
- Upload the video as **unlisted** or private-link per the submission guide; paste its URL into the
  placeholder there. Verify the link opens in a signed-out browser.
