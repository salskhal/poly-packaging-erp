// Real-browser end-to-end check of the M3 workflows (headless Chrome/Edge over the
// Chrome DevTools Protocol). Every write goes through the UI to the real API and
// database. IT CHANGES DATA: run it only against a disposable, freshly seeded
// instance, never the primary demonstration database.
//   WORKFLOWS_ON_DISPOSABLE_DATA=yes WEB_URL=http://127.0.0.1:3001 \
//   SHOTS=<dir for screenshots> node scripts/browser-workflows.mjs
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
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : `  -> ${String(detail).replace(/\s+/g, " ").slice(0, 400)}`}`);
  if (!ok) failures += 1;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const profile = mkdtempSync(join(tmpdir(), "pp-profile-"));
const proc = spawn(BROWSER, ["--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
  "--no-first-run", "--no-default-browser-check", "--window-size=1440,1200", "about:blank"], { stdio: "ignore" });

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
const exceptions = [];
const posts = [];
ws.addEventListener("message", (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) {
    pending.get(msg.id)(msg);
    pending.delete(msg.id);
  }
  if (msg.method === "Runtime.exceptionThrown") exceptions.push(msg.params.exceptionDetails?.exception?.description ?? msg.params.exceptionDetails?.text);
  if (msg.method === "Network.requestWillBeSent" && msg.params.request.method === "POST") posts.push(msg.params.request.url);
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
async function waitFor(predicate, timeout = 20000) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    if (await evaluate(`(() => { try { return !!(${predicate}); } catch { return false; } })()`)) return true;
    await sleep(150);
  }
  return false;
}
// Pages kept alive for back navigation are hidden with display:none; only the
// visible page counts, both for text (innerText) and for controls.
const VISIBLE = "const vis = (s) => [...document.querySelectorAll(s)].find((e) => e.offsetParent !== null);";
const text = async () => ((await evaluate("document.body ? document.body.innerText : ''")) ?? "").toLowerCase();
const shows = (needle) => `document.body.innerText.toLowerCase().includes(${JSON.stringify(needle.toLowerCase())})`;
const path = () => evaluate("location.pathname");
const hydrated = (selector) => `(() => { ${VISIBLE} const e = vis(${JSON.stringify(selector)}); return e && Object.keys(e).some((k) => k.startsWith('__reactProps')); })()`;

async function goto(url, marker) {
  await send("Page.navigate", { url: `${WEB}${url}` });
  await sleep(300);
  await waitFor("document.readyState === 'complete' && !document.querySelector('[aria-busy=true]')");
  if (marker) await waitFor(shows(marker));
}
async function shot(name) {
  const r = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true });
  if (r.result?.data) writeFileSync(join(SHOTS, `${name}.png`), Buffer.from(r.result.data, "base64"));
}
/** Set a React-controlled field the way a user edit would. */
async function fill(selector, value) {
  if (!(await waitFor(hydrated(selector)))) return false;
  return evaluate(`(() => { ${VISIBLE} const e = vis(${JSON.stringify(selector)});
    const proto = e.tagName === 'SELECT' ? HTMLSelectElement : e.tagName === 'TEXTAREA' ? HTMLTextAreaElement : HTMLInputElement;
    Object.getOwnPropertyDescriptor(proto.prototype, 'value').set.call(e, ${JSON.stringify(value)});
    e.dispatchEvent(new Event(e.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }));
    return e.value === ${JSON.stringify(value)}; })()`);
}
async function click(testid, times = 1) {
  const selector = `[data-testid="${testid}"]`;
  if (!(await waitFor(`${hydrated(selector)} && (() => { ${VISIBLE} return !vis(${JSON.stringify(selector)}).disabled; })()`))) return false;
  return evaluate(`(() => { ${VISIBLE} const e = vis(${JSON.stringify(selector)}); for (let i = 0; i < ${times}; i++) e.click(); return true; })()`);
}
const exists = (testid) => evaluate(`(() => { ${VISIBLE} return !!vis('[data-testid="${testid}"]'); })()`);
const disabled = (testid) => evaluate(`(() => { ${VISIBLE} return vis('[data-testid="${testid}"]')?.disabled === true; })()`);
const inner = (testid) => evaluate(`(() => { ${VISIBLE} return vis('[data-testid="${testid}"]')?.innerText ?? ''; })()`);
async function outcome(testid = "command-success") {
  await waitFor(`(() => { ${VISIBLE} return !!vis('[data-testid="${testid}"]'); })()`);
  return inner(testid);
}
async function api(url) {
  return evaluate(`fetch(${JSON.stringify(url)}, { credentials: 'same-origin' }).then(async (r) => ({ status: r.status, body: await r.json() }))`);
}
async function rawPost(url, body) {
  return evaluate(`(() => { const csrf = document.cookie.split('; ').find((c) => c.startsWith('pp_csrf='))?.slice(8);
    return fetch(${JSON.stringify(url)}, { method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf, 'Idempotency-Key': 'browser-direct-' + Date.now() },
      body: ${JSON.stringify(JSON.stringify(body))} }).then(async (r) => ({ status: r.status, body: await r.json() })); })()`);
}
const stock = async (id) => Number((await api(`/api/inventory/${id}`)).body.on_hand_qty);

async function login(username) {
  await send("Network.clearBrowserCookies");
  await goto("/login");
  await waitFor(hydrated("form button[type=submit]"));
  await evaluate(`(() => {
    document.querySelector('input[name=username]').value = ${JSON.stringify(username)};
    document.querySelector('input[name=password]').value = ${JSON.stringify(PASSWORD)};
    document.querySelector('form button[type=submit]').click();
  })()`);
  return waitFor(`location.pathname === '/' && ${shows("My operational tasks")} && !document.querySelector('[aria-busy=true]')`);
}

/** Fill the form and ask the server for a preview. */
async function previewRequest(material, vendor, quantity) {
  await goto("/purchase-requests/new", "New purchase request");
  await fill("select[name=material_id]", material);
  await fill("select[name=vendor_id]", vendor);
  await fill("input[name=quantity]", quantity);
  await click("preview");
  return (await outcome("preview-result")).toLowerCase();
}
async function createRequest(material, vendor, quantity) {
  await previewRequest(material, vendor, quantity);
  await click("submit-request");
  const message = await outcome();
  return message.match(/PR-\d{4}-\d+/)?.[0];
}
async function decide(prId, decision, comment) {
  await goto(`/purchase-requests/${prId}`, "Approval steps");
  if (comment) await fill("textarea[name=comment]", comment);
  await click(decision);
  await click("confirm");
  return outcome();
}
async function receive(poId, quantity, clicks = 1) {
  await goto(`/purchase-orders/${poId}`, "Goods receipt history");
  await fill("input[name=quantity]", quantity);
  await click("post-receipt");
  await click("confirm", clicks);
  return outcome();
}

await send("Page.enable");
await send("Runtime.enable");
await send("Network.enable");

try {
  // ---- 1. Employee raises a request ----------------------------------------------------------
  check("employee signs in", await login("ravi@polypack.example"), await path());
  const before = await stock("INV002");
  let t = await previewRequest("RM002", "VEND001", "1000");
  check("preview shows the server-calculated value and one approval stage", t.includes("aed 9,400") && t.includes("karan"), t);
  check("preview saves nothing", (await api("/api/purchase-requests?mine=true")).body.items.every((r) => Number(r.quantity) !== 1000 || r.material.id !== "RM002"));
  await shot("m3-01-preview");
  await click("submit-request");
  let message = await outcome();
  const pr1 = message.match(/PR-\d{4}-\d+/)?.[0];
  check("request submitted with value and status", Boolean(pr1) && message.includes("AED 9,400") && message.includes("Pending Manager Approval"), message);
  await shot("m3-02-submitted");

  t = await previewRequest("RM002", "VEND001", "1000");
  check("duplicate request is blocked in the form", t.includes("cannot be submitted") && t.includes(pr1.toLowerCase()) && (await disabled("submit-request")), t);
  await shot("m3-03-duplicate");
  t = await previewRequest("RM006", "VEND005", "100");
  check("inactive vendor is blocked in the form (BR04)", t.includes("cannot be submitted") && t.includes("vend005") && (await disabled("submit-request")), t);

  await goto(`/purchase-requests/${pr1}`, "Approval steps");
  check("requester has no approve control on their own request", !(await exists("approve")));
  const step1 = (await api(`/api/purchase-requests/${pr1}`)).body.approval_steps[0].step_id;
  const forged = await rawPost(`/api/approvals/${step1}/decision`, { decision: "approve", expected_version: 1 });
  check("a direct approval call by the requester is refused", forged.status === 403, JSON.stringify(forged));
  check("no purchase order before approval", (await api(`/api/purchase-requests/${pr1}`)).body.purchase_order_id === null);

  const pr2 = await createRequest("RM005", "VEND003", "2000");
  check("second request needs two stages", Boolean(pr2) && (await api(`/api/purchase-requests/${pr2}`)).body.approval_steps.length === 2, pr2);
  const pr3 = await createRequest("RM002", "VEND001", "500");
  check("third request (to be rejected) submitted", Boolean(pr3), pr3);

  // ---- 2. Manager decides ---------------------------------------------------------------------
  check("manager signs in", await login("karan@polypack.example"));
  await goto("/approvals", "Approvals assigned to me");
  t = await text();
  check("approvals list shows the assigned requests", t.includes(pr1.toLowerCase()) && t.includes(pr2.toLowerCase()), t);
  await shot("m3-04-approvals");
  await goto(`/purchase-requests/${pr1}`, "Approval steps");
  await click("approve");
  check("approval asks for confirmation before sending", await exists("confirm"));
  await shot("m3-05-confirm");
  posts.length = 0;
  await click("confirm", 3);
  message = await outcome();
  const po1 = message.match(/PO-\d{4}-\d+/)?.[0];
  check("approval creates a purchase order", Boolean(po1) && message.includes("Approved"), message);
  check("triple click sent one decision", posts.filter((u) => u.includes("/decision")).length === 1, posts.join(" "));
  await shot("m3-06-approved");
  check("inventory unchanged before receipt", (await stock("INV002")) === before);

  message = await decide(pr2, "approve");
  check("first of two stages does not create a PO", message.includes("Pending Finance Approval") && !/PO-\d{4}/.test(message), message);
  await goto(`/purchase-requests/${pr3}`, "Approval steps");
  check("rejecting without a comment is not possible", await disabled("reject"));
  message = await decide(pr3, "reject", "Not required this month");
  check("rejected request produces no PO", message.includes("Rejected") && (await api(`/api/purchase-requests/${pr3}`)).body.purchase_order_id === null, message);

  check("finance signs in", await login("laila@polypack.example"));
  message = await decide(pr2, "approve");
  check("finance approval completes the two-stage request", /PO-\d{4}-\d+/.test(message), message);

  // ---- 3. Requester sees confirmation; cannot receive ------------------------------------------
  check("requester signs in again", await login("ravi@polypack.example"));
  await goto("/notifications", "Simulated outbox");
  t = await text();
  check("requester notified of the purchase order", t.includes(po1.toLowerCase()), t);
  check("email and Teams are labelled as simulated", t.includes("simulated – not delivered") && t.includes("(simulated)"));
  const unread = (await api("/api/notifications")).body.unread;
  await click("mark-read");
  await sleep(1500);
  check("mark as read is persisted", (await api("/api/notifications")).body.unread === unread - 1);
  await shot("m3-07-notifications");
  await goto(`/purchase-orders/${po1}`, "Goods receipt history");
  check("non-receiving employee sees why they cannot receive", (await exists("receipt-unavailable")) && !(await exists("post-receipt")));
  await goto("/audit");
  check("employee is denied the audit trail", await waitFor(shows("You do not have access")));
  await goto("/sales-orders/SO-2026-204", "Hold review and release");
  check("employee has no hold controls", !(await exists("authorise-release")) && !(await exists("release")));

  // ---- 4. Receiving ----------------------------------------------------------------------------
  check("procurement user signs in", await login("nadia@polypack.example"));
  message = await receive(po1, "5000");
  t = (await inner("command-error")) || "";
  check("over-receipt is refused without a success message", t.length > 0 && !(await exists("command-success")) && (await stock("INV002")) === before, t || message);
  message = await receive(po1, "400");
  check("partial receipt posted", message.includes("Partially Received") && (await stock("INV002")) === before + 400, message);
  await shot("m3-08-partial-receipt");
  posts.length = 0;
  message = await receive(po1, "600", 3);
  check("final receipt completes the order", message.includes("Received") && (await stock("INV002")) === before + 1000, message);
  check("triple click sent one receipt", posts.filter((u) => u.includes("/receipts")).length === 1, posts.join(" "));
  const po = (await api(`/api/purchase-orders/${po1}`)).body;
  check("two receipts in history, nothing outstanding", po.goods_receipts.length === 2 && Number(po.outstanding_quantity) === 0, JSON.stringify(po.goods_receipts));
  await shot("m3-09-received");
  await goto("/purchase-orders/PO-2026-101", "Goods receipt history");
  check("unknown legacy received quantity cannot be received against", (await exists("receipt-unavailable")) && !(await exists("post-receipt")));
  await goto("/inventory/INV002", "Movement history");
  t = await text();
  check("movement history references the purchase order", t.includes(po1.toLowerCase()), t);
  await shot("m3-10-movements");
  await goto("/inventory", "Raw-material reorder positions");
  check("reorder view reflects current stock", (await text()).includes("rm002"));

  // ---- 5. BR07 -----------------------------------------------------------------------------------
  check("finance signs in for the hold review", await login("laila@polypack.example"));
  await goto("/sales-orders/SO-2026-204", "Hold review and release");
  check("release is not offered before a review", !(await exists("release")));
  await fill("textarea[name=review-reason]", "Credit position reviewed with the customer");
  await click("authorise-release");
  await click("confirm");
  await outcome();
  check("review recorded; order still on hold", (await api("/api/sales-orders/SO-2026-204")).body.status === "On Hold");
  await shot("m3-11-reviewed");
  await click("release");
  await click("confirm");
  await waitFor(shows("was released"));
  check("order released as a separate step", (await api("/api/sales-orders/SO-2026-204")).body.status === "Released");
  await shot("m3-12-released");

  // ---- 6. Audit ----------------------------------------------------------------------------------
  await goto(`/audit?q=${pr1}`, "Audit trail");
  t = await text();
  check("finance sees the request's audit trail with its value", t.includes("purchase_request.created") && t.includes("9400"), t);
  await shot("m3-13-audit");
  check("administrator signs in", await login("imran@polypack.example"));
  await goto(`/audit?q=${pr1}`, "Audit trail");
  t = await text();
  check("administrator sees events with values withheld", t.includes("withheld:") && !t.includes("9400") && !t.includes("9,400"), t);
  await goto("/purchase-requests/new", "New purchase request");
  check("administrator cannot raise requests", (await waitFor(shows("You cannot raise purchase requests"))) && !(await exists("preview")));

  // ---- 7. Failure handling -----------------------------------------------------------------------
  check("employee signs in for failure cases", await login("ravi@polypack.example"));
  await previewRequest("RM002", "VEND001", "321");
  await send("Network.setCookie", { name: "pp_csrf", value: "x".repeat(43), url: WEB, path: "/" });
  await click("submit-request");
  t = await outcome("command-error");
  check("CSRF failure is shown and nothing is reported as saved", t.toLowerCase().includes("security token") && !(await exists("command-success")), t);
  check("nothing was created", (await api("/api/purchase-requests?mine=true")).body.items.every((r) => Number(r.quantity) !== 321));
  check("employee signs in again", await login("ravi@polypack.example"));
  await previewRequest("RM002", "VEND001", "322");
  await send("Network.deleteCookies", { name: "pp_session", url: WEB });
  await click("submit-request");
  check("expired session sends the user to sign-in", await waitFor("location.pathname === '/login'"), await path());

  check("no uncaught browser exceptions", exceptions.length === 0, exceptions.join(" | "));
} catch (error) {
  check("walkthrough ran to completion", false, error?.stack ?? error);
  await shot("m3-failure");
} finally {
  ws.close();
  proc.kill();
}
console.log(`\n${checks - failures}/${checks} workflow browser checks passed · screenshots: ${SHOTS}`);
process.exit(failures ? 1 : 0);
