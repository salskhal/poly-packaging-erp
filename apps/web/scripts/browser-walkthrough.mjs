// Real-browser walkthrough of the M2 pages (headless Chrome/Edge over the Chrome
// DevTools Protocol; no extra dependencies). Unlike smoke*.mjs this runs the
// browser's JavaScript: hydration, client-side navigation, the login form, sign-out,
// the back button and switching users in the same tab.
//   BROWSER="C:/Program Files/Google/Chrome/Application/chrome.exe" WEB_URL=http://127.0.0.1:3000 \
//   SHOTS=<dir for screenshots> node scripts/browser-walkthrough.mjs
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const WEB = (process.env.WEB_URL ?? "http://127.0.0.1:3000").replace(/\/$/, "");
const BROWSER = process.env.BROWSER ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";
const SHOTS = process.env.SHOTS ?? mkdtempSync(join(tmpdir(), "pp-shots-"));
const PORT = 9300 + Math.floor(Math.random() * 500);
mkdirSync(SHOTS, { recursive: true });
const envFile = resolve(import.meta.dirname, "../../../.env");
const PASSWORD = process.env.DEMO_USER_PASSWORD ??
  (existsSync(envFile) ? readFileSync(envFile, "utf8").split(/\r?\n/).find((l) => l.startsWith("DEMO_USER_PASSWORD="))?.slice(19) : undefined);
if (!PASSWORD) throw new Error("DEMO_USER_PASSWORD not set");

let failures = 0;
let checks = 0;
function check(name, ok, detail = "") {
  checks += 1;
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : `  -> ${String(detail).slice(0, 300)}`}`);
  if (!ok) failures += 1;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const profile = mkdtempSync(join(tmpdir(), "pp-profile-"));
const proc = spawn(BROWSER, ["--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
  "--no-first-run", "--no-default-browser-check", "--window-size=1440,1000", "about:blank"], { stdio: "ignore" });

async function target() {
  for (let i = 0; i < 50; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      const page = list.find((t) => t.type === "page");
      if (page) return page.webSocketDebuggerUrl;
    } catch { /* not up yet */ }
    await sleep(200);
  }
  throw new Error("browser did not start");
}

const ws = new WebSocket(await target());
await new Promise((r) => ws.addEventListener("open", r, { once: true }));
let nextId = 0;
const pending = new Map();
ws.addEventListener("message", (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) {
    pending.get(msg.id)(msg);
    pending.delete(msg.id);
  }
});
function send(method, params = {}) {
  const id = ++nextId;
  ws.send(JSON.stringify({ id, method, params }));
  return new Promise((r) => pending.set(id, r));
}
async function evaluate(expression) {
  const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  return r.result?.result?.value;
}
async function waitFor(predicate, timeout = 15000) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    if (await evaluate(`(() => { try { return !!(${predicate}); } catch { return false; } })()`)) return true;
    await sleep(150);
  }
  return false;
}
const text = async () => ((await evaluate("document.body ? document.body.innerText : ''")) ?? "").toLowerCase();
const shows = (needle) => `document.body.innerText.toLowerCase().includes(${JSON.stringify(needle.toLowerCase())})`;
// React attaches __reactProps$… to hydrated DOM nodes: clicking earlier does nothing.
const HYDRATED = "[...document.querySelectorAll('button')].some(b => b.textContent.includes('Sign out') && Object.keys(b).some(k => k.startsWith('__reactProps')))";
const path = () => evaluate("location.pathname + location.search");
async function goto(url) {
  await send("Page.navigate", { url: `${WEB}${url}` });
  await sleep(300);
  await waitFor("document.readyState === 'complete'");
}
async function shot(name) {
  const r = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
  if (r.result?.data) writeFileSync(join(SHOTS, `${name}.png`), Buffer.from(r.result.data, "base64"));
}
async function clickLink(label) {
  await waitFor(HYDRATED);
  return evaluate(`(() => { const a = [...document.querySelectorAll('nav a')].find(x => x.textContent.trim() === ${JSON.stringify(label)}); if (!a) return false; a.click(); return true; })()`);
}
async function login(username) {
  await goto("/login");
  // the submit button is enabled only once React has attached the form handler
  await waitFor("!!document.querySelector('form button[type=submit][data-ready=true]:not([disabled])')");
  await evaluate(`(() => {
    document.querySelector('input[name=username]').value = ${JSON.stringify(username)};
    document.querySelector('input[name=password]').value = ${JSON.stringify(PASSWORD)};
    document.querySelector('form button[type=submit]').click();
  })()`);
  return waitFor(`location.pathname === '/' && ${shows("My operational tasks")} && !document.querySelector('[aria-busy=true]') && ${HYDRATED}`, 20000);
}
async function logout() {
  await waitFor(HYDRATED);
  await evaluate("[...document.querySelectorAll('button')].find(b => b.textContent.includes('Sign out'))?.click()");
  return waitFor("location.pathname === '/login'");
}

await send("Page.enable");
await send("Runtime.enable");
const consoleErrors = [];
ws.addEventListener("message", (ev) => {
  const m = JSON.parse(ev.data);
  if (m.method === "Runtime.exceptionThrown") consoleErrors.push(m.params.exceptionDetails?.text);
});

try {
  // ---- Employee (EMP001, Production) ----
  check("employee signs in through the form", await login("ravi@polypack.example"), await path());
  let t = await text();
  check("overview hydrated with live identity", t.includes("ravi menon") && t.includes("uncovered shortages"));
  check("employee nav hides Receivables and Approvals", !(await evaluate("[...document.querySelectorAll('nav a')].some(a => ['Receivables','Approvals'].includes(a.textContent.trim()))")));
  await shot("01-employee-overview");
  check("client navigation to Inventory", (await clickLink("Inventory")) && (await waitFor(shows("Remaining uncovered"))));
  t = await text();
  check("inventory shows four classifications", ["Shortage – uncovered", "Shortage – covered by inbound PO", "Shortage – inbound unconfirmed", "Sufficient"].every((s) => t.includes(s.toLowerCase())));
  check("inventory shows RM001 indeterminate remaining shortfall", t.includes("indeterminate (unknown inbound)"));
  await shot("02-employee-inventory");
  check("client navigation to Sales orders", (await clickLink("Sales orders")) && (await waitFor(shows("SO-2026-204"))));
  await shot("03-employee-sales-orders");
  await evaluate("[...document.querySelectorAll('a')].find(a => a.textContent.trim() === 'SO-2026-204')?.click()");
  check("sales order detail shows BR07 review notice", await waitFor(shows("Authorised hold review required (BR07)")));
  await shot("04-employee-so-204");
  await goto("/receivables");
  check("typed URL to /receivables is denied by the server", await waitFor(shows("You do not have access")));
  check("no receivable data in the denied page", !(await text()).includes("inv-syn"));
  await goto("/purchase-requests/PR-2026-001");
  check("another user's purchase request is not found", await waitFor(shows("Not found")));
  await goto("/inventory");
  await waitFor(shows("Remaining uncovered"));

  // ---- Sign out; the back button must not show protected data ----
  check("employee signs out", await logout(), await path());
  await evaluate("history.back()");
  await sleep(1500);
  await waitFor("document.readyState === 'complete'");
  t = await text();
  check(`back after sign-out shows no protected data (at ${await path()})`, !t.includes("ravi menon") && !t.includes("remaining uncovered") && !t.includes("rm002"), t.slice(0, 200));

  // ---- Finance (EMP004) in the same tab ----
  check("finance signs in in the same tab", await login("laila@polypack.example"), await path());
  t = await text();
  check("no trace of the previous user", !t.includes("ravi menon"));
  check("finance overview shows overdue receivables", t.includes("overdue receivables"));
  check("client navigation to Receivables", (await clickLink("Receivables")) && (await waitFor(shows("Supplemental demonstration data"))));
  check("receivables list includes synthetic invoices", (await text()).includes("inv-syn-0005"));
  await shot("05-finance-receivables");
  await evaluate("history.back()");
  await waitFor("location.pathname === '/'");
  check("back navigation within the session still shows the finance user", (await text()).includes("laila ahmed"));
  check("finance signs out", await logout());

  // ---- Manager (EMP003) ----
  check("manager signs in", await login("karan@polypack.example"));
  t = await text();
  check("manager tasks include approvals and hold review", t.includes("decide pr-2026-001") && t.includes("hold review required for so-2026-204"));
  await shot("06-manager-overview");
  check("client navigation to Approvals", (await clickLink("Approvals")) && (await waitFor(shows("PR-2026-002"))));
  check("client navigation to Purchase orders", (await clickLink("Purchase orders")) && (await waitFor(shows("PO-2026-101"))));
  t = await text();
  check("PO-2026-101 received quantity shown as not recorded", t.includes("not recorded"));
  await shot("07-manager-purchase-orders");
  check("manager signs out", await logout());

  // ---- Administrator (EMP005) ----
  check("admin signs in", await login("imran@polypack.example"));
  check("client navigation to Purchase orders (admin)", (await clickLink("Purchase orders")) && (await waitFor(shows("PO-2026-101"))));
  t = await text();
  check("admin sees PO values as Restricted", t.includes("restricted") && !t.includes("aed 39,000"));
  check("client navigation to Employees (admin)", (await clickLink("Employees")) && (await waitFor(shows("Meera Das"))));
  check("admin sees the account-status column", await evaluate("[...document.querySelectorAll('th')].some(th => th.textContent === 'Sign-in account')"));
  await shot("08-admin-employees");
  await goto("/receivables");
  check("admin denied receivables", await waitFor(shows("You do not have access")));
  check("admin signs out", await logout());

  check("no uncaught browser exceptions", consoleErrors.length === 0, consoleErrors.join(" | "));
} finally {
  ws.close();
  proc.kill();
}
console.log(`\n${checks - failures}/${checks} browser checks passed · screenshots: ${SHOTS}`);
process.exit(failures ? 1 : 0);
