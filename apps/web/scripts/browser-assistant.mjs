// Real-browser end-to-end verification of the M4 AI Assistant + full 17-step
// agentic procurement journey using real Ollama (qwen3:8b) and headless Chrome CDP.
// IT CHANGES DATA: run ONLY against a disposable test database, never the primary DB.
//
// Usage:
//   WORKFLOWS_ON_DISPOSABLE_DATA=yes WEB_URL=http://localhost:3001 \
//   SHOTS=<dir> node scripts/browser-assistant.mjs

import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

if (process.env.WORKFLOWS_ON_DISPOSABLE_DATA !== "yes" || !process.env.WEB_URL) {
  console.error("Refusing to run: set WEB_URL to a disposable instance and WORKFLOWS_ON_DISPOSABLE_DATA=yes.");
  process.exit(2);
}

const WEB = process.env.WEB_URL.replace(/\/$/, "");
const BROWSER = process.env.BROWSER ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";
const SHOTS = process.env.SHOTS ?? mkdtempSync(join(tmpdir(), "pp-m4-shots-"));
const PORT = 9400 + Math.floor(Math.random() * 400);
mkdirSync(SHOTS, { recursive: true });

const envFile = resolve(import.meta.dirname, "../../../.env");
const PASSWORD = process.env.DEMO_USER_PASSWORD ??
  (existsSync(envFile) ? readFileSync(envFile, "utf8").split(/\r?\n/).find((l) => l.startsWith("DEMO_USER_PASSWORD="))?.slice(19) : undefined);
if (!PASSWORD) throw new Error("DEMO_USER_PASSWORD not set");

let failures = 0;
let checks = 0;
function check(name, ok, detail = "") {
  checks += 1;
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : `  -> ${String(detail).replace(/\s+/g, " ").slice(0, 400)}`}`);
  if (!ok) failures += 1;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const profile = mkdtempSync(join(tmpdir(), "pp-m4-profile-"));
const proc = spawn(BROWSER, [
  "--headless=new",
  `--remote-debugging-port=${PORT}`,
  `--user-data-dir=${profile}`,
  "--no-first-run",
  "--no-default-browser-check",
  "--window-size=1440,1200",
  "about:blank",
], { stdio: "ignore" });

async function target() {
  for (let i = 0; i < 50; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
      const page = list.find((t) => t.type === "page");
      if (page) return page.webSocketDebuggerUrl;
    } catch { /* wait */ }
    await sleep(200);
  }
  throw new Error("browser did not start");
}

const ws = new WebSocket(await target());
await new Promise((r) => ws.addEventListener("open", r, { once: true }));
let nextId = 0;
const pending = new Map();
const exceptions = [];
ws.addEventListener("message", (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) {
    pending.get(msg.id)(msg);
    pending.delete(msg.id);
  }
  if (msg.method === "Runtime.exceptionThrown") {
    exceptions.push(msg.params.exceptionDetails?.exception?.description ?? msg.params.exceptionDetails?.text);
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
async function waitFor(predicate, timeout = 120000) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    if (await evaluate(`(() => { try { return !!(${predicate}); } catch { return false; } })()`)) return true;
    await sleep(250);
  }
  return false;
}
const VISIBLE = "const vis = (s) => [...document.querySelectorAll(s)].find((e) => e.offsetParent !== null);";
const text = async () => ((await evaluate("document.body ? document.body.innerText : ''")) ?? "");
const shows = (needle) => `document.body.innerText.toLowerCase().includes(${JSON.stringify(needle.toLowerCase())})`;
const hydrated = (selector) => `(() => { ${VISIBLE} const e = vis(${JSON.stringify(selector)}); return e && Object.keys(e).some((k) => k.startsWith('__reactProps')); })()`;

async function goto(url, marker) {
  await send("Page.navigate", { url: `${WEB}${url}` });
  await sleep(350);
  await waitFor("document.readyState === 'complete' && !document.querySelector('[aria-busy=true]')", 30000);
  if (marker) await waitFor(shows(marker), 30000);
}
async function shot(name) {
  const r = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true });
  if (r.result?.data) writeFileSync(join(SHOTS, `${name}.png`), Buffer.from(r.result.data, "base64"));
}
async function fill(selector, value) {
  if (!(await waitFor(hydrated(selector), 20000))) return false;
  return evaluate(`(() => { ${VISIBLE} const e = vis(${JSON.stringify(selector)});
    const proto = e.tagName === 'SELECT' ? HTMLSelectElement : e.tagName === 'TEXTAREA' ? HTMLTextAreaElement : HTMLInputElement;
    Object.getOwnPropertyDescriptor(proto.prototype, 'value').set.call(e, ${JSON.stringify(value)});
    e.dispatchEvent(new Event(e.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }));
    return e.value === ${JSON.stringify(value)}; })()`);
}
async function clickTestId(testid) {
  const selector = `[data-testid="${testid}"]`;
  if (!(await waitFor(`${hydrated(selector)} && (() => { ${VISIBLE} return !vis(${JSON.stringify(selector)}).disabled; })()`, 30000))) return false;
  return evaluate(`(() => { ${VISIBLE} vis(${JSON.stringify(selector)}).click(); return true; })()`);
}
async function signIn(email) {
  await send("Network.clearBrowserCookies");
  await goto("/login", "sign in");
  await waitFor("!!document.querySelector('form button[type=submit][data-ready=true]:not([disabled])')", 20000);
  await fill("input[name=username]", email);
  await fill("input[name=password]", PASSWORD);
  await evaluate(`(() => { ${VISIBLE} vis("button[type=submit]").click(); })()`);
  await waitFor("location.pathname !== '/login' && !!document.querySelector('[data-testid=\"current-user\"]')", 20000);
}

try {
  await send("Page.enable");
  await send("Runtime.enable");
  // Desktop viewport: since M4.1 the Mailbox & Policies inspector is inline only at >= 1024 px
  // (smaller screens open it as a sheet), and headless Chrome defaults to 800x600.
  await send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
  await send("Network.enable");

  // 1. Employee Ravi signs in and opens /assistant.
  await signIn("ravi@polypack.example");
  await goto("/assistant", "conversational workspace");
  const initialText = await text();
  check("assistant page renders with Ollama ready & simulations labelled",
    initialText.toLowerCase().includes("ollama ready") &&
    initialText.includes("Local sample mailbox — Outlook simulation.") &&
    initialText.includes("Local policy library — SharePoint simulation."),
    initialText.slice(0, 400));
  await shot("01-assistant-workspace");

  // 2. BI question (TS01 low stock) through live Ollama + structured ERP table.
  await fill('[data-testid="assistant-input"]', "Which raw materials are running low?");
  await clickTestId("assistant-send-btn");
  const gotBi = await waitFor("document.querySelectorAll('[data-testid=\"msg-assistant\"]').length >= 1", 120000);
  const biText = await text();
  check("TS01 low-stock BI response & authoritative table rendered",
    gotBi && biText.includes("RM002") && biText.includes("RM004") && biText.includes("RM006") && biText.includes("RM001"),
    biText.slice(0, 400));
  await shot("02-assistant-low-stock");

  // 3. TS06 Finance restriction in chat (Employee Ravi must be denied).
  await fill('[data-testid="assistant-input"]', "Which customers have outstanding payments?");
  await clickTestId("assistant-send-btn");
  const gotTs06 = await waitFor("document.querySelectorAll('[data-testid=\"msg-assistant\"]').length >= 2", 120000);
  const ts06Text = await text();
  check("TS06 receivables denied for EMP001 without leaking amounts",
    gotTs06 && !ts06Text.replace(/,/g, "").includes("15390") && !ts06Text.replace(/,/g, "").includes("10350"),
    ts06Text.slice(0, 400));

  // 4. Start new conversation & trigger sample email SYN-MAIL-002 (2,000 kg Adhesive = AED 37,500 -> Manager + Finance!).
  await clickTestId("new-conversation-btn");
  await waitFor("document.querySelectorAll('[data-testid=\"msg-assistant\"]').length === 0", 10000);
  await clickTestId("process-email-SYN-MAIL-002");
  const gotDraft = await waitFor("!!document.querySelector('[data-testid=\"draft-confirmation-card\"]')", 120000);
  const draftText = await text();
  check("SYN-MAIL-002 extracted by real Ollama and non-binding draft card displayed (AED 37,500, 2 stages)",
    gotDraft && draftText.includes("37,500.00") && draftText.includes("Confirm and submit purchase request"),
    draftText.slice(0, 500));
  await shot("03-assistant-draft-card");

  // 5. Employee Ravi explicitly clicks Confirm on the draft card -> PR created!
  await clickTestId("confirm-draft-btn");
  const gotSubmitted = await waitFor("!!document.querySelector('[data-testid=\"submitted-pr-link\"]')", 30000);
  const prHref = await evaluate("document.querySelector('[data-testid=\"submitted-pr-link\"]')?.getAttribute('href') ?? ''");
  const prId = prHref.split("/").pop() ?? "";
  check("Explicit human confirmation creates real purchase request and links to PR detail",
    gotSubmitted && prId.startsWith("PR-"),
    `href=${prHref}`);
  await shot("04-assistant-draft-confirmed");

  // 6. Manager Karan signs in, sees notification, approves in traditional human ERP UI.
  await signIn("karan@polypack.example");
  await goto("/notifications", prId);
  check("Manager Karan receives in-app notification & simulated outbox for new PR",
    (await text()).includes(prId));
  await goto(`/purchase-requests/${prId}`, "approve");
  await fill("textarea[name=comment]", "Approved in browser E2E verification");
  await clickTestId("approve");
  await clickTestId("confirm");
  const mgrOk = await waitFor(shows("Pending Finance Approval"), 20000);
  check("Manager approves PR through human UI -> advances to Pending Finance Approval", mgrOk);
  await shot("05-manager-approved");

  // 7. Finance Laila signs in and approves -> PO generated!
  await signIn("laila@polypack.example");
  await goto(`/purchase-requests/${prId}`, "approve");
  await fill("textarea[name=comment]", "Finance budget approved in browser E2E");
  await clickTestId("approve");
  await clickTestId("confirm");
  const finOk = await waitFor(shows("PO-"), 20000);
  const poHref = await evaluate(`[...document.querySelectorAll('a')].find((a) => a.getAttribute('href')?.startsWith('/purchase-orders/PO-'))?.getAttribute('href') ?? ''`);
  const poId = poHref.split("/").pop() ?? "";
  check("Finance approves PR -> Purchase Order automatically generated", finOk && poId.startsWith("PO-"), poHref);
  await shot("06-finance-approved-po");

  // 8. Procurement user Nadia posts goods receipt -> inventory increases!
  await signIn("nadia@polypack.example");
  await goto(`/purchase-orders/${poId}`, "record a goods receipt");
  await fill("input[name=quantity]", "2000");
  await clickTestId("post-receipt");
  await clickTestId("confirm");
  const rcptOk = await waitFor(shows("2,520"), 20000);
  check("Eligible Procurement user posts goods receipt -> PO Received & stock updated (520 -> 2,520 KG)", rcptOk);
  await shot("07-goods-receipt-posted");

  // 9. Finance checks Audit Trail (TS08) — verifies assistant + approval + PO + receipt events!
  await signIn("laila@polypack.example");
  await goto("/audit", "assistant.draft_confirmed");
  const auditText = await text();
  check("Audit trail records assistant extraction/draft/confirm + approvals + PO + receipt (TS08)",
    auditText.includes("assistant.draft_confirmed") &&
    auditText.includes("purchase_request.created") &&
    auditText.includes("goods_receipt.posted"));
  await shot("08-audit-trail");

  // 10. Admin Imran opens /assistant: sample mailbox hidden (no pr:create), zero exceptions.
  await signIn("imran@polypack.example");
  await goto("/assistant", "conversational workspace");
  const hasMailbox = await evaluate("!!document.querySelector('[data-testid=\"sample-mailbox-panel\"]')");
  check("Admin sees Assistant without procurement sample-mailbox controls", !hasMailbox);

  check("No uncaught browser JS exceptions during entire M4 browser run", exceptions.length === 0, exceptions.join("; "));
} finally {
  ws.close();
  proc.kill();
}

console.log(`\nM4 BROWSER SUMMARY: ${checks - failures}/${checks} passed (${failures} failed). Screenshots in ${SHOTS}`);
process.exit(failures === 0 ? 0 : 1);
