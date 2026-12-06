# Microsoft Feasibility and Integration Architecture

**Status:** Updated in M4 (2026-12-05). The environment findings are as reported by the candidate. The Microsoft integration designs remain **architecture only** unless the status table explicitly says implemented or simulated. Microsoft claims cite Microsoft Learn (retrieved 2026-12-05).

## 1. Environment access findings (reported, not re-tested)

| Check | Result |
|---|---|
| Sign-in to Power Apps (university Microsoft account) | ✅ Succeeded |
| Access the university's default Dataverse environment | ✅ Succeeded |
| View standard Dataverse table definitions | ✅ Succeeded |
| Create custom tables / import data | ❌ Appeared restricted: *"One or more commands are unavailable due to your current privileges for this environment."* |
| Power Platform Admin Center: list environments | ❌ Failed to fetch |
| Create a dedicated (developer/trial) environment | ❌ Unsuccessful; root cause not independently confirmed |

**Interpretation (assumption):** the account most likely holds only Basic User–level privileges in a tenant-managed default environment, and tenant governance blocks environment creation. That is common in university tenants. It has not been confirmed and does not need to be.

**Decision (confirmed):** use the assessment's explicit fallback. PDF p4: *"If you cannot access a Dynamics 365 environment, implement the data model and business processes using PostgreSQL or Dataverse. Clearly identify simulated versus actual integrations."* There will be no further provisioning attempts, no licence purchases and no changes to the university environment.

## 2. Integration status disclosure (to be repeated in README and demo)

| Component | Prototype status | What actually runs | Production target |
|---|---|---|---|
| Dynamics 365 / Dataverse | **Replaced by local implementation** | PostgreSQL schema + FastAPI services implement the ERP entities and workflows | D365 Supply Chain Management (F&O) or Business Central; or Dataverse custom tables for a Power Apps–based solution |
| `ErpGateway` interface | **Planned (Postgres adapter only)** | All services call the gateway/repositories | `DataverseGateway` / `FnoODataGateway`: **architecture only** |
| Microsoft Graph | **Architecture only** | Typed interfaces + production stubs in `app/integrations/microsoft.py` (M5): every Graph/Teams/Dataverse method raises `503 INTEGRATION_NOT_CONFIGURED`, never fakes success; tested | Entra app registration, least-privilege permissions |
| Outlook | **Simulated (functional local adapter — M4)** | `app/integrations/mailbox.py` (**Local sample mailbox — Outlook simulation.**) reads allowlisted synthetic sample emails from `seed/sample_emails/` | Graph `GET /users/{mailbox}/mailFolders/inbox/messages/delta` + change notifications |
| SharePoint | **Simulated (functional local adapter — M4)** | `app/services/documents.py` (**Local policy library — SharePoint simulation.**) searches synthetic policy docs in `seed/documents/` via PostgreSQL FTS with classification filtering | Graph driveItem listing/search on a policy library |
| Microsoft Teams | **Simulated (M3)** | `outbound_messages` row with an Adaptive Card payload, status `SIMULATED_SENT` | Teams Workflows webhook or Graph chat message / bot |
| Power Automate | **Implemented as deterministic Python equivalent (M3)** | Deterministic approval workflow services (not live Power Automate) | Optional: Power Automate approvals over Dataverse |
| Entra ID | **Architecture only** | Local username/password (Argon2id) + server-side session cookie (implemented and verified in M1) | OIDC sign-in, app roles mapped to RBAC |
| AI agents + LLM | **Implemented and verified (M4)** | LangGraph `StateGraph` (`InMemorySaver`, `interrupt()`) + `langchain-ollama` (`qwen3:8b`, local CPU) with 18 role-filtered typed tools | Same pattern; optionally Azure OpenAI / Foundry, or D365 ERP MCP tools |

**Wording rule for all deliverables:** never say "sent to Teams", "read from Outlook" or "stored in SharePoint" without the word *simulated* or *local*.

## 3. Production integration design

### 3.1 Which Dynamics 365 product?
Poly Packaging is a discrete/process manufacturer, so the realistic targets are:
- **Dynamics 365 Supply Chain Management + Finance** (F&O apps). OData data entities, for example `PurchaseOrderHeadersV2` / lines, backed by `PurchPurchaseOrderHeaderV2Entity`, which is dual-write-mapped to Dataverse `msdyn_purchaseorders` ([CDM entity](https://learn.microsoft.com/en-us/common-data-model/schema/core/operationscommon/entities/supplychain/procurementandsourcing/purchpurchaseorderheaderv2entity), [dual-write mapping](https://learn.microsoft.com/en-us/dynamics365/fin-ops-core/dev-itpro/data-entities/dual-write/mapping-reference), [PO overview](https://learn.microsoft.com/en-us/dynamics365/supply-chain/procurement/purchase-order-overview)). F&O has native purchase requisitions and workflow approvals, so in production the custom approval engine would largely become **configuration**.
- **Dynamics 365 Business Central** (SMB). API v2.0 `companies({id})/purchaseOrders` with `purchaseOrderLines` and a bound `receiveAndInvoice` action; PATCH uses `If-Match` ETags ([purchaseOrder resource](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/api-reference/v2.0/resources/dynamics_purchaseorder), [create](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/api-reference/v2.0/api/dynamics_purchaseorder_create)).
- **Dataverse** only (Power Apps model-driven app). Custom tables `pp_purchaserequest` etc. via the Web API: `POST /api/data/v9.2/<entityset>`, `@odata.bind` for lookups, upsert by alternate key with `PATCH` ([create row](https://learn.microsoft.com/en-us/power-apps/developer/data-platform/webapi/create-entity-web-api), [upsert](https://learn.microsoft.com/en-us/power-apps/developer/data-platform/use-upsert-insert-update-record)).

Each product exposes **different APIs**. The `ErpGateway` interface keeps business-facing operations (`get_inventory`, `create_purchase_request`, `create_purchase_order`, `post_goods_receipt`) independent of them, with one adapter per product.

### 3.2 Local → Dataverse concept mapping

| Local (PostgreSQL) | Dataverse / D365 concept |
|---|---|
| Table, e.g. `purchase_requests` | Custom table `pp_purchaserequest` (publisher prefix) or F&O `PurchReqTable` |
| Natural key `PR-2026-001` | Primary name column + **alternate key** (enables idempotent upsert) |
| FK column | Lookup column (`@odata.bind`) |
| Status text + CHECK | Choice (option set) + Status/Status Reason |
| `app_role` + permission map | **Security roles** (table privileges with access levels User / BU / Parent-child BU / Organization) + business units ([security roles](https://learn.microsoft.com/en-us/power-platform/admin/security-roles-privileges), [security concepts](https://learn.microsoft.com/en-us/power-apps/developer/data-platform/security-concepts)) |
| Row scoping (own PRs) | User-level Read privilege on `pp_purchaserequest`; owner = requester |
| Service validators | Business rules (simple) / plug-ins (server-side, transactional) / Custom API |
| Approval engine | Power Automate *Start and wait for an approval* (Dataverse-backed approvals) or F&O workflow ([approvals](https://learn.microsoft.com/en-us/power-automate/modern-approvals), [sequential approvals](https://learn.microsoft.com/en-us/power-automate/sequential-modern-approvals)) |
| `audit_events` | Dataverse auditing + custom audit table for agent tool calls |
| Configuration vs customisation | Tables/columns/roles/business rules/flows = configuration; plug-ins/Custom APIs/PCF = customisation |

### 3.3 Authentication and permissions (production)
- **Users:** Entra ID OIDC sign-in to the portal. Entra app roles or groups map to Employee/Manager/Finance/Admin.
- **Backend → Dataverse/F&O:**
  - *Delegated* (on-behalf-of) tokens when acting for a user, so D365 security roles apply to that user.
  - An *application user* (service principal with its own security role) for background jobs. Prefer delegated for agent actions so the agent can never exceed the user.
- **Graph:** least-privilege permissions per adapter.
  - Mail ingestion: `Mail.ReadBasic.All` / `Mail.Read` application permission on one shared mailbox, restricted with an Exchange **application access policy** ([message delta](https://learn.microsoft.com/en-us/graph/api/message-delta?view=graph-rest-1.0), [list messages](https://learn.microsoft.com/en-us/graph/api/user-list-messages?view=graph-rest-1.0)).
  - SharePoint: prefer `Sites.Selected`. Note that **driveItem search does not support `Sites.Selected`**, so use folder listing + a local index, or accept `Files.Read.All` ([driveItem search](https://learn.microsoft.com/en-us/graph/api/driveitem-search?view=graph-rest-1.0)).
- Secrets in Azure Key Vault; managed identity where hosted on Azure.

### 3.4 Teams notifications
Office 365 connectors (classic incoming webhooks) in Teams were scheduled for retirement with a **18–22 May 2026 rollout**, per Microsoft's April 2026 update to the retirement notice. Earlier deadlines were extended several times, so re-check the notice before the review. The supported replacement is the **Workflows** app trigger *"When a Teams webhook request is received"*, posting Adaptive Cards ([Teams webhooks and connectors](https://learn.microsoft.com/en-us/microsoftteams/platform/webhooks-and-connectors/what-are-webhooks-and-connectors), [retirement notice](https://devblogs.microsoft.com/microsoft365dev/retirement-of-office-365-connectors-within-microsoft-teams/)). Actionable approve/reject buttons in Teams would use Power Automate Approvals or a bot, with the decision **still validated by the backend approval API**.

### 3.5 Failure handling against Microsoft APIs
- Honour `429` + `Retry-After`; otherwise exponential backoff with jitter. Retry only idempotent operations ([Graph throttling](https://learn.microsoft.com/en-us/graph/throttling-limits), [best practices](https://learn.microsoft.com/en-us/graph/best-practices-concept)).
- Dataverse writes: upsert by alternate key makes creates retry-safe; ETag `If-Match` for optimistic concurrency.
- Outbox pattern: commit the business change locally, then deliver to Teams/Outlook asynchronously with retries and a dead-letter status.
- Correlation ID propagated to all outbound calls and the audit log.

### 3.6 Dynamics 365 ERP MCP (production agent path)
Microsoft now provides a **Dynamics 365 ERP MCP server** for finance and operations apps.
- It exposes data tools (read/write data entities), form tools and action tools, discovered at runtime per the user's security roles.
- It is reached at `https://<environment>/mcp`, with an Entra app registration (`mcp.tools` delegated permission) and an admin-maintained *Allowed MCP clients* list.
- **The authenticated user can never do more through MCP than in the F&O client.**

Sources: [Build an agent with D365 ERP MCP](https://learn.microsoft.com/en-us/dynamics365/fin-ops-core/dev-itpro/copilot/build-agent-mcp), [MCP security](https://learn.microsoft.com/en-us/dynamics365/fin-ops-core/dev-itpro/copilot/mcp/mcp-security), [ERP Analytics MCP (preview)](https://learn.microsoft.com/en-us/dynamics365/finance/business-performance-analytics/erp-analytics-mcp-overview).

**How the prototype would use it:** the LangGraph tool layer stays the same shape. Read tools could call ERP MCP data tools, but **write tools would still go through our deterministic service / F&O workflow** so the approval policy is enforced. This is the same principle the prototype demonstrates locally. Use MCP as a defence talking point and architecture-only.

## 4. Production architecture diagram (draft for M6)

```mermaid
flowchart TB
  subgraph Users
    EMP[Employee] & MGR[Manager / Finance]
  end
  subgraph M365[Microsoft 365]
    OUT[Outlook shared mailbox]
    SP[SharePoint policy library]
    TEAMS[Teams: Workflows webhook / bot]
  end
  ENTRA[Microsoft Entra ID<br/>OIDC, app roles, OBO tokens]
  GRAPH[Microsoft Graph API]
  subgraph App[Poly Packaging AI layer]
    PORTAL[Web portal + chat]
    API[FastAPI services<br/>approval policy, idempotency, audit]
    AGENT[LangGraph agents<br/>BI · Procurement · Operations]
    LLM[LLM: Ollama local or Azure-hosted]
  end
  subgraph D365[Dynamics 365 / Power Platform]
    DV[(Dataverse)]
    FNO[D365 SCM/Finance or Business Central]
    MCP[D365 ERP MCP server]
    PA[Power Automate<br/>approvals, notifications]
  end
  EMP & MGR --> PORTAL --> API
  PORTAL -. sign-in .-> ENTRA
  API --> AGENT --> LLM
  AGENT -- read tools --> MCP --> FNO
  API -- Web API / OData (OBO token) --> DV & FNO
  FNO <-- dual-write --> DV
  API -- Graph --> GRAPH --> OUT & SP & TEAMS
  DV -- row trigger --> PA --> TEAMS
  PA -- approval outcome --> API
```

In the **prototype diagram** (M6), Dataverse/F&O is replaced by PostgreSQL, Graph/Outlook/SharePoint/Teams are shown as local/simulated adapters with dashed borders, and a legend marks Implemented / Simulated / Architecture-only.
