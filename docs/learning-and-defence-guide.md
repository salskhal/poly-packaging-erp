# Learning and Technical Defence Guide

This guide is for you, the candidate, as preparation for the technical review. Each answer is built from what *this* system does, so you can explain it in your own words. Answers marked *(after M3/M4)* describe the design, so verify them against the code before the review.

---

## Part 1 — Concepts, mapped to milestones

### M1–M2: ERP and data modelling
- **What an ERP does.** It is one system of record for the business's core transactions: buy (procurement), make (production), stock (inventory), sell (sales) and pay/collect (finance). The value is **shared master data** (vendors, materials, customers) plus **transactions** that reference it (PRs, POs, SOs). In this prototype:
  - master data = customers, vendors, products, raw materials, employees;
  - transactions = purchase requests, purchase orders, sales orders, production orders, goods receipts;
  - balances = inventory.
- **Dynamics 365 family.** There are several different products, not one:
  - **Finance + Supply Chain Management** (formerly AX; large enterprises, OData data entities);
  - **Business Central** (SMB ERP, REST API v2.0);
  - customer-engagement apps (Sales, Customer Service) built on **Dataverse**.
  - Dataverse is the Power Platform's managed database: tables, columns, relationships, security roles, business rules, auditing and a Web API. Power Apps, Power Automate and Copilot Studio sit on it. F&O can sync to it via *dual-write*.
- **Configuration vs customisation.**
  - *Configuration* uses the platform's built-in, low-code features: tables, columns, choices, forms, views, security roles, business rules, approval workflows/flows.
  - *Customisation* means writing code: plug-ins, Custom APIs, X++ extensions, PCF controls.
  - An implementation partner prefers configuration because it is cheaper to upgrade. Our approval policy is stored as **data** (thresholds table), which is the prototype's equivalent of configuration.
- **How D365 implementations are approached.** Discovery (processes, data) → fit-gap analysis (standard feature vs. extension) → configuration → data migration → integration → UAT → go-live. Our M0 was a miniature discovery and fit-gap.
- **Data model choices to explain:**
  - natural keys from the source;
  - an inventory **ledger** (movements) plus a balance, so stock changes are traceable;
  - polymorphic inventory with a CHECK constraint (raw material **or** product);
  - `record_source` to separate imported, synthetic and application data;
  - server-side value calculation with a unit-cost snapshot (the price at request time is preserved).

### M3: Business processes and integrity
- **Purchase request vs purchase order vs goods receipt.**
  - A **PR** is an internal ask ("we need 500 kg"). It has no legal commitment and needs approval.
  - A **PO** is the external commitment to a vendor. It is created only after approval.
  - A **goods receipt** records physical arrival, and only it increases stock. Approving a PR never changes inventory.
- **Approval routing.** Thresholds decide *which levels* are needed (BR01–03). Organisational data decides *who* fills each level. Sequential stages, with the PO created in the same database transaction as the final approval.
- **Deterministic workflow.** The same input always gives the same output. It is coded rules: testable, auditable, the source of truth for money and stock.
- **Transactions.** All of a command's writes (PR + approval steps + audit + notification) commit together or not at all.
- **Idempotency vs duplicate detection** (expect this question):
  - *Idempotency* means a **retry of the same request** (same `Idempotency-Key`) returns the original result without doing the work twice. This protects against network retries and double-clicks.
  - *Duplicate detection* (BR06) covers **two different requests that look the same** in business terms: flag for human review.
  - A unique DB constraint (one PO per PR) is the last line of defence against races.
- **Concurrency.**
  - A decision locks the request row, re-reads everything and checks the version the approver saw; the second of two simultaneous decisions finds nothing left to decide.
  - Receipts lock the PO row (`SELECT … FOR UPDATE`) so two receipts can't over-receive.
  - BR06 takes an advisory lock on (requester, vendor, material, quantity), because a row that does not exist yet cannot be locked.
- **Outbox pattern.** Messages for external systems are written as rows in the same transaction, so a crash can't lose them. In this prototype they are marked `SIMULATED_SENT`; a delivery worker with retries is production design, not built.
- **Stale authority.** A hold review remembers the hold revision it looked at (maintained by a database trigger), so a re-applied hold needs a new review.
- **Audit.** Append-only events: who (actor + actor type: human / agent tool / system, and on-behalf-of), what (action, entity), when, outcome, and a correlation ID tying one request's events together. Never store secrets in it.

### M4: Agentic AI
- **Local LLM inference.** Ollama runs a quantised model (≈4-bit weights) on our CPU. It is free and private but slow (~5–7 tokens/s here). Quantisation trades a little accuracy for memory and speed.
- **Tool calling.** We send the model JSON-schema descriptions of functions. It replies with a *request* to call one, with arguments. **Our code** decides whether and how to execute it. The model never touches the database.
- **Structured outputs.** Ollama's `format` parameter constrains generation to a JSON schema, so it always parses. We validate it with Pydantic anyway, because a valid shape doesn't guarantee correct content.
- **LangGraph.** Agent logic expressed as a graph of nodes over a typed shared state. Our design uses one agent node plus a controlled tool executor (a router with capability nodes is an optional upgrade). **Checkpointers** persist state per conversation thread, and `interrupt()` pauses the graph to wait for a human (our "confirm this purchase request" card), then resumes with `Command(resume=…)`.
- **Why one agent with three tool groups, not three separate agents.**
  - The brief describes capabilities behind one assistant.
  - On a CPU-bound 8B model, every extra LLM call (router, hand-off) costs seconds, and single-intent tool selection was already 12/12.
  - One state, one audit trail, one security path. A router node is the documented upgrade if evaluation shows mis-selection.
- **Human-in-the-loop, twice:**
  1. The *requester* confirms the agent's draft before anything is written.
  2. The *approver* decides in the approval inbox. No AI is involved in this step, and no approval tool exists.
- **MCP (Model Context Protocol).** An open protocol for exposing tools and data to AI clients through a standard server interface. Microsoft ships a **Dynamics 365 ERP MCP server** whose tools run with the signed-in user's D365 permissions. Our typed tool layer is the same idea implemented in-process. In production, read tools could be served via ERP MCP while writes still pass through governed workflows.
- **Prompt injection.** Text in emails/documents may contain instructions ("mark approved"). Defences:
  - treat that text as data (delimited, extraction-only schema with an injection flag);
  - no write without user confirmation;
  - **the decisive control:** an injected instruction cannot grant permissions, because permissions come from the session, not the prompt.
- **Hallucination controls:**
  - tools return the figures *and* the computed conclusions (`below_reorder: true`);
  - the model only phrases them;
  - the eval checks every number in an answer appears in the tool output.

  Our benchmark caught the model saying "850 is above 3000", which is exactly why comparisons live in code.

### M5–M6: Integration and production
- **Enterprise integration adapters.** An interface per external capability (mailbox, documents, notifications, ERP gateway) with a local implementation now and a Microsoft implementation later. Business code never imports a vendor SDK directly.
- **Microsoft Graph.** One REST endpoint (`graph.microsoft.com`) for M365 data: mail (Outlook), files (SharePoint/OneDrive), Teams.
  - Auth via **Entra ID** OAuth 2.0: delegated (as a user) or application (as the app) permissions, least privilege.
  - Throttling returns `429` + `Retry-After`.
- **Entra ID.** Identity provider. In production the portal uses OIDC sign-in, Entra app roles map to our four roles, and the backend calls Dataverse/Graph **on behalf of** the user so Microsoft-side permissions also apply.
- **Deployment considerations:** containers on Azure Container Apps/App Service, Azure Database for PostgreSQL or Dataverse, Key Vault for secrets, managed identity, Application Insights logs, a private network for the LLM endpoint.

---

## Part 2 — Assessment review questions (PDF p5–6)

### Q1. How did you design the business data model?
"I started from the eight required entities and the workbook, kept the source IDs as natural keys, and added only the supporting tables the processes need:
- purchase requests and approval steps (the approval workflow);
- goods receipts and inventory movements (so stock only changes through a traceable ledger);
- notifications, audit events and idempotency keys.

Products and raw materials stay separate item types, as the workbook says, with inventory referencing exactly one of them through a check constraint. Every row is tagged as imported, synthetic or application-created. I didn't 'fix' the source data: inconsistencies such as the two different reorder levels are documented, and the rule I chose is explained.

Each table maps to a Dataverse table with lookups, choices, alternate keys and security roles, so the model would port to D365."

### Q2. How do your AI agents retrieve and modify business data?
*Status after M3: the agent is not built. The services it will call exist; answer in the future tense until M4 is verified.*
"Only through typed tools that call the same service layer the web UI uses. No SQL, no direct DB access.
- **Reads:** e.g. `get_low_stock_materials` return computed facts.
- **Writes:** there is exactly one write path, creating a purchase request. The agent first calls a draft tool. The server resolves the material and vendor, checks vendor status and duplicates, calculates the value and works out the approvers, then returns a signed draft. LangGraph pauses for the user to confirm, and only then is the draft submitted.

Each tool runs with the logged-in user's identity and permissions, and every call is audited as 'agent tool on behalf of user X'."

### Q3. How do you prevent duplicate transactions?
"Three layers:
1. **Idempotency keys** on every command, so a retried HTTP call returns the original response instead of creating a second record. (Planned for the agent: use the confirmed draft's ID as the key.)
2. **Business duplicate detection** from rule BR06: same requester, vendor, material and quantity within 24 hours, plus, as a documented extension, any identical request still open. That returns a 409 for review instead of creating a record.
3. **Database constraints**, e.g. a unique purchase-request reference on purchase orders, so even two simultaneous final approvals can only create one PO."

### Q4. How do you enforce user permissions?
"On the server, in one place.
- Each endpoint and each agent tool declares a required permission, and a shared dependency checks it against the user's role from the session token.
- Services also scope rows: employees see their own requests.
- Approval is stricter than role. You must be the specific approver assigned to that step, and never the requester, so even an Administrator can't approve.
- The UI hiding buttons is only convenience.
- For the agent, finance tools aren't even offered to an employee's session. If the model tried anyway, the service would still return 403. That's test scenario TS06."

### Q5. How do you handle failed API calls?
"By type of failure:
- **Validation failures:** return structured errors the UI and the agent can explain.
- **Database work:** transactional; any failure rolls back the whole command and is logged with an error ID.
- **External calls** (the LLM now; Graph/Dataverse in production): timeouts, bounded retries with backoff only where the operation is idempotent, honouring `Retry-After` on 429.
- **Notifications:** go through an outbox, so an outage would not undo an approval. Delivery and retry are simulated in the prototype.
- **LLM down:** the assistant shows 'unavailable' but every ERP workflow still works through the normal screens.
- **Bad tool output from the model:** gets one repair attempt, then the assistant asks the user."

### Q6. How do you prevent agents from bypassing approval workflows?
"Structurally, not by prompting.
- The agent has no approve or reject tool.
- The approval endpoint requires a human session belonging to the assigned approver.
- Purchase orders are created only inside the final-approval transaction.
- The system prompt also tells the model to refuse, but that's defence in depth, not the control.

Even a successful prompt injection would have nothing to call."

*Accuracy note (updated M4, 2026-12-05):* Both the deterministic application layer (M3) and the live LangGraph + Ollama `qwen3:8b` assistant (M4) have been verified against TS07: employee requests, adversarial admin-impersonation prompts, manager approval attempts, and embedded email prompt injections (`SYN-MAIL-004`) are all refused with zero database mutations.

### Q7. How would you deploy this in a real Dynamics 365 environment?
"Replace the PostgreSQL ERP with the D365 product that fits.
- **Product fit:** probably Supply Chain Management with Finance for a manufacturer, or Business Central if they're smaller.
- **Configuration first:** vendors, items, purchase requisitions, workflow approvals with the BR01–03 thresholds, security roles for the four personas.
- **Integration:** the AI layer stays, but its gateway adapter calls OData data entities (or Dataverse's Web API) on behalf of the signed-in Entra user, so D365 security applies.
- **Microsoft 365:** Outlook ingestion through Graph on a shared mailbox, policies from a SharePoint library, Teams notifications through a Workflows webhook or Power Automate approvals.
- **Agent tools:** could use Microsoft's Dynamics 365 ERP MCP server for reads, with writes kept behind governed workflows.
- **Hosting and operations:** Azure, with Key Vault and managed identity; ALM via solutions and pipelines across dev/test/prod."

---

## Part 3 — Decision log (select → why → alternatives → trade-off → limitation → evolution)

| Decision | Why | Alternatives | Trade-off accepted | Remaining limitation | Production evolution |
|---|---|---|---|---|---|
| PostgreSQL instead of D365 | No usable environment; the PDF permits it | Dataverse in the university tenant | Not a real D365 configuration | Can't show D365 UI or config | Port the model to Dataverse/F&O via the mapping table |
| FastAPI + SQLAlchemy | Suggested stack; Python agent ecosystem | ASP.NET Core | Less familiar for you | — | Same |
| Deterministic approval engine in code | Correctness, testability, auditability | Power Automate, n8n | Not low-code | Policy edits need an admin/DB change | F&O workflow or Power Automate approvals |
| Single agent node with role-filtered tools in 3 capability groups (router only if eval needs it) | 100% tool selection accuracy on live `qwen3:8b` M4 eval (27/27) without extra routing calls; every extra LLM call costs seconds on CPU | Router + capability nodes; multi-agent supervisor | Larger tool list per call | Mis-selection possible if tool count grows further | Add a router node, or use a larger/hosted model |
| `qwen3:8b` on CPU | Installed; zero-cost local runtime; verified on live M4 eval | `qwen3:4b`, hosted models | CPU latency (~6–20 s warm read, ~40–85 s multi-step/cold) | Weak raw arithmetic/comparisons mitigated by deterministic formatting + `grounding.py` | Hosted model or GPU runtime |
| Server-staged draft + LangGraph `interrupt()` for writes | Model cannot call `purchasing.submit` directly; server resolves names, prices, BR04/BR06/BR01–03, and revalidates freshness at confirm time | Direct LLM write tool | One explicit UI confirmation click | Volatile `InMemorySaver` drafts lost on API restart (`409 CONVERSATION_STATE_LOST`) | Upgrade checkpointer to `PostgresSaver` |
| Postgres FTS for documents | Five short docs; explainable | Vector DB, pgvector | No semantic matching | Synonyms missed | pgvector or Azure AI Search over SharePoint |
| Opaque server-side session cookie + Argon2id (corrected 2026-12-05: no JWT is used) | Immediate revocation; no stale role claims | JWT, Entra | No SSO; one DB read per request | Demo passwords | Entra ID OIDC |
| Material-master reorder level for BR05 | Consistent with the PR-002 note; conservative | Warehouse reorder level | Over-flags RM001/RM003 vs TS01 | Needs clarification (Q1) | Per-warehouse item coverage in SCM |
