# Poly Packaging ERP — web portal

Next.js 16.5 (App Router, Cache Components) + React 19 + Tailwind CSS 4.
See the repository [README](../../README.md) for setup. Scripts:

| Script | Purpose |
|---|---|
| `npm run dev` | Development server on http://localhost:3000 (proxies `/api/*` to `API_INTERNAL_URL`) |
| `npm run build` / `npm run start` | Production build / server |
| `npm run lint` · `npm run typecheck` | ESLint · TypeScript |
| `npm run smoke` | Login integration smoke test against a running stack |

`AGENTS.md` is generated and maintained by the Next.js tooling.
