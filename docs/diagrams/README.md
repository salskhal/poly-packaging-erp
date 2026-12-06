# Architecture diagrams

Editable [Mermaid](https://mermaid.js.org/) sources (`.mmd`) with rendered SVG and PNG exports. SVGs open in any browser; GitHub also renders the `.mmd` sources.

| | Diagram | Source | Rendered |
|---|---|---|---|
| A | Implemented system architecture: users, Next.js, FastAPI, auth, RBAC, LangGraph, typed tools, deterministic services, PostgreSQL, Ollama, simulated Microsoft services, trust boundaries (AI vs deterministic colour-coded) | [a-system-architecture.mmd](a-system-architecture.mmd) | [svg](a-system-architecture.svg) · [png](a-system-architecture.png) |
| B | Entity relationship diagram, derived from the live schema (Alembic head `0004`) | [b-erd.mmd](b-erd.mmd) | [svg](b-erd.svg) · [png](b-erd.png) |
| C | Agent execution and governance: trusted context, role-filtered tools, validation, grounding, non-binding draft, confirmation interrupt, freshness check, transactional submission, human-only approval, failure paths | [c-agent-governance.mmd](c-agent-governance.mmd) | [svg](c-agent-governance.svg) · [png](c-agent-governance.png) |
| D | End-to-end procurement sequence, from request to goods receipt, inventory, notification and audit | [d-procurement-sequence.mmd](d-procurement-sequence.mmd) | [svg](d-procurement-sequence.svg) · [png](d-procurement-sequence.png) |
| E | **Proposed** Microsoft production architecture, with prototype components labelled actual or simulated and Microsoft components labelled proposed (architecture only) | [e-microsoft-production.mmd](e-microsoft-production.mmd) | [svg](e-microsoft-production.svg) · [png](e-microsoft-production.png) |

**Reading note.** Diagram B shows keys and the constraints that carry business rules; it omits ordinary
columns, and the partial unique index on identical open purchase requests and the append-only grants on
`audit_events` are noted in comments in the source. Diagram E is a proposal: no Dynamics 365, Dataverse, Graph, Entra ID,
Teams or Power Automate integration exists in the prototype.

**Re-rendering** (not a project dependency; needs Node and a Chromium browser):

```powershell
npm install --prefix $env:TEMP\mmdc @mermaid-js/mermaid-cli
$env:PUPPETEER_EXECUTABLE_PATH = "C:\Program Files\Google\Chrome\Application\chrome.exe"
& "$env:TEMP\mmdc\node_modules\.bin\mmdc.cmd" -i a-system-architecture.mmd -o a-system-architecture.svg -p puppeteer.json -c mermaid-config.json
```
