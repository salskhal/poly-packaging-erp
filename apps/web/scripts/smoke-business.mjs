// M2 business-page smoke test against a RUNNING stack (Next.js + FastAPI + PostgreSQL).
// HTTP only: it requests the server-rendered HTML through the real Next.js server
// (/api rewrite -> FastAPI). It does NOT run browser JavaScript and is not a browser test.
//   WEB_URL=http://localhost:3000 DEMO_USER_PASSWORD=... node scripts/smoke-business.mjs
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

const WEB = (process.env.WEB_URL ?? "http://localhost:3000").replace(/\/$/, "");
const ORIGIN = new URL(WEB).origin;
function demoPassword() {
  if (process.env.DEMO_USER_PASSWORD) return process.env.DEMO_USER_PASSWORD;
  const envFile = resolve(import.meta.dirname, "../../../.env");
  if (existsSync(envFile)) {
    const line = readFileSync(envFile, "utf8").split(/\r?\n/).find((l) => l.startsWith("DEMO_USER_PASSWORD="));
    if (line) return line.slice("DEMO_USER_PASSWORD=".length);
  }
  throw new Error("DEMO_USER_PASSWORD not set");
}
const PASSWORD = demoPassword();

let failures = 0;
let checks = 0;
function check(name, ok, detail = "") {
  checks += 1;
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : `  -> ${detail}`}`);
  if (!ok) failures += 1;
}

async function session(username) {
  const res = await fetch(`${WEB}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Origin: ORIGIN },
    body: JSON.stringify({ username, password: PASSWORD }),
  });
  if (res.status !== 200) throw new Error(`login ${username}: ${res.status}`);
  const jar = res.headers.getSetCookie().map((c) => c.split(";")[0]).join("; ");
  return async (path) => {
    const r = await fetch(`${WEB}${path}`, { headers: { Cookie: jar }, redirect: "manual" });
    return { status: r.status, headers: r.headers, html: await r.text() };
  };
}

const has = (html, ...s) => s.every((x) => html.includes(x));
const lacks = (html, ...s) => s.every((x) => !html.includes(x));

// 1. Every protected business page redirects anonymous users.
for (const p of ["/inventory", "/sales-orders", "/receivables", "/purchase-requests/PR-2026-001", "/employees"]) {
  const r = await fetch(`${WEB}${p}`, { redirect: "manual" });
  check(`anonymous ${p} -> /login`, r.status === 307 && r.headers.get("location")?.endsWith("/login"), `${r.status}`);
}

// 2. Pages render live data for each role, with server-side restrictions.
const ravi = await session("ravi@polypack.example"); // EMPLOYEE, Production
const karan = await session("karan@polypack.example"); // MANAGER
const laila = await session("laila@polypack.example"); // FINANCE
const imran = await session("imran@polypack.example"); // ADMIN

const PAGES = ["/", "/inventory", "/raw-materials", "/raw-materials/RM001", "/products", "/products/SKU005",
  "/customers", "/customers/CUST005", "/vendors", "/vendors/VEND005", "/purchase-requests",
  "/purchase-orders", "/purchase-orders/PO-2026-101", "/sales-orders", "/sales-orders/SO-2026-204",
  "/production-orders", "/employees"];
for (const [who, get] of [["employee", ravi], ["manager", karan], ["finance", laila], ["admin", imran]]) {
  for (const p of PAGES) {
    const r = await get(p);
    check(`${who} ${p} renders`, r.status === 200 && !r.html.includes("The data could not be loaded"), String(r.status));
  }
  const r = await get("/inventory");
  const cc = r.headers.get("cache-control") ?? "";
  check(`${who} protected HTML is not cacheable (${cc})`, cc.includes("no-store") || cc.includes("private"), cc);
}

let r = await ravi("/inventory");
check("inventory: four classifications from live data", has(r.html, "Shortage – uncovered", "Shortage – covered by inbound PO", "Shortage – inbound unconfirmed", "Sufficient", "RM002", "RM004", "RM006"));
check("inventory: material and warehouse thresholds both labelled", has(r.html, "Material reorder level", "Warehouse minimum"));
check("inventory: RM001 remaining shortfall indeterminate", has(r.html, "Indeterminate (unknown inbound)"));
r = await ravi("/inventory?coverage=BELOW_REORDER_UNCOVERED");
// RM005 still appears in the "Sufficient" summary card; the filtered table has no row link to it.
check("inventory filter: uncovered only", has(r.html, 'href="/raw-materials/RM002"', 'href="/raw-materials/RM006"') && lacks(r.html, 'href="/raw-materials/RM005"', 'href="/raw-materials/RM003"'));
r = await ravi("/sales-orders?attention_only=true");
check("sales orders: attention filter shows SO-202 and SO-204 with reasons", has(r.html, "SO-2026-202", "SO-2026-204", "Pending Inventory", "Customer on hold"));
r = await karan("/sales-orders/SO-2026-204");
check("sales order detail: BR07 review notice, no release action", has(r.html, "Authorised hold review required (BR07)") && lacks(r.html, ">Release<"));
r = await ravi("/purchase-orders/PO-2026-101");
check("PO-2026-101: received quantity not recorded, outstanding unknown", has(r.html, "Not recorded in source", "Outstanding quantity unknown"));

// Purchase-request scoping.
r = await ravi("/purchase-requests");
check("employee sees only own PR", has(r.html, "PR-2026-003") && lacks(r.html, "PR-2026-001", "PR-2026-004"));
r = await ravi("/purchase-requests/PR-2026-001");
check("employee cannot open another user's PR", has(r.html, "Not found") && lacks(r.html, "Magenta", "LLDPE Resin"));
r = await karan("/purchase-requests");
check("manager sees assigned PRs", has(r.html, "PR-2026-001", "PR-2026-002", "PR-2026-004"));

// Finance restriction (TS06) through pages.
r = await laila("/receivables");
check("finance receivables: data with synthetic disclosure", has(r.html, "Supplemental demonstration data", "INV-SYN-0005", "Cedar Homecare Products"));
for (const [who, get] of [["employee", ravi], ["admin", imran], ["manager", karan]]) {
  r = await get("/receivables");
  check(`${who} receivables page denied by server`, has(r.html, "You do not have access") && lacks(r.html, "INV-SYN", "Supplemental demonstration data"));
  r = await get("/customers/CUST005");
  check(`${who} customer detail hides receivables`, has(r.html, "restricted to the Finance role") && lacks(r.html, "INV-SYN", "4,950"));
}
r = await ravi("/");
check("employee nav hides Receivables/Approvals", lacks(r.html, ">Receivables<", ">Approvals<"));
r = await laila("/");
check("finance overview shows overdue receivables", has(r.html, "Overdue receivables", "synthetic data"));

// Administrator field-level filtering.
r = await imran("/purchase-orders");
check("admin sees POs without values", has(r.html, "PO-2026-101", "Restricted") && lacks(r.html, "AED 39,000"));
r = await laila("/purchase-orders");
check("finance sees PO values", has(r.html, "AED 39,000.00"));
r = await imran("/employees");
check("admin employee list shows account status only", has(r.html, ">Sign-in account<") && lacks(r.html, "$argon2"));
r = await ravi("/employees");
check("employee directory has no account column", lacks(r.html, ">Sign-in account<", "$argon2"));

// Overview tasks are role-scoped.
r = await karan("/");
check("manager tasks: approvals, replenishment, hold review", has(r.html, "Decide PR-2026-001", "Replenish RM002", "Hold review required for SO-2026-204"));
r = await imran("/");
check("admin overview: no commercial or finance sections", has(r.html, "Not shown for your role") && lacks(r.html, "Overdue receivables", "Order intake"));

console.log(`\n${checks - failures}/${checks} checks passed`);
process.exit(failures ? 1 : 0);
