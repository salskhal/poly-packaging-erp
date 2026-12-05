// Login integration smoke test against a RUNNING stack (Next.js + FastAPI + PostgreSQL).
// Exercises the real browser path: Next.js server -> /api rewrite -> FastAPI.
//   WEB_URL=http://localhost:3000 DEMO_USER_PASSWORD=... node scripts/smoke.mjs
// DEMO_USER_PASSWORD falls back to the repository .env file.
import { readFileSync, existsSync } from "node:fs";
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
const USERS = [
  ["ravi@polypack.example", "Ravi Menon", "Employee"],
  ["nadia@polypack.example", "Nadia Farooq", "Employee"],
  ["karan@polypack.example", "Karan Shah", "Manager"],
  ["laila@polypack.example", "Laila Ahmed", "Finance"],
  ["imran@polypack.example", "Imran Qureshi", "Administrator"],
  ["meera@polypack.example", "Meera Das", "Employee"],
];

let failures = 0;
function check(name, ok, detail = "") {
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : `  -> ${detail}`}`);
  if (!ok) failures += 1;
}
function cookiesFrom(res) {
  return Object.fromEntries(res.headers.getSetCookie().map((c) => c.split(";")[0].split("=")).map(([k, ...v]) => [k, v.join("=")]));
}
const cookieHeader = (jar) => Object.entries(jar).map(([k, v]) => `${k}=${v}`).join("; ");

async function login(username, password = PASSWORD) {
  return fetch(`${WEB}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Origin: ORIGIN },
    body: JSON.stringify({ username, password }),
  });
}

// 1. Unauthenticated access to the app is redirected to /login.
let res = await fetch(`${WEB}/`, { redirect: "manual" });
check("unauthenticated / redirects to /login", res.status === 307 && res.headers.get("location")?.endsWith("/login"), `${res.status} ${res.headers.get("location")}`);
res = await fetch(`${WEB}/login`);
check("login page renders", res.status === 200 && (await res.text()).includes("Sign in"), String(res.status));

// 2. Wrong password is rejected through the proxy.
res = await login("ravi@polypack.example", "definitely-wrong-password");
check("wrong password -> 401", res.status === 401, String(res.status));

// 3. Every demo user can sign in and sees their own identity in the authenticated shell.
for (const [username, fullName, roleLabel] of USERS) {
  res = await login(username);
  const jar = cookiesFrom(res);
  check(`login ${username}`, res.status === 200 && jar.pp_session && jar.pp_csrf, String(res.status));
  const page = await fetch(`${WEB}/`, { headers: { Cookie: cookieHeader(jar) } });
  const html = await page.text();
  check(`shell shows ${fullName} (${roleLabel})`, page.status === 200 && html.includes(fullName) && html.includes(roleLabel), String(page.status));
  if (username.startsWith("ravi")) {
    check("employee nav hides Receivables/Approvals", !html.includes(">Receivables<") && !html.includes(">Approvals<"));
  }
  if (username.startsWith("laila")) {
    check("finance nav shows Receivables", html.includes("Receivables"));
  }

  // 4. Logout needs the CSRF token; afterwards the old cookie no longer works.
  if (username.startsWith("karan")) {
    let out = await fetch(`${WEB}/api/auth/logout`, { method: "POST", headers: { Cookie: cookieHeader(jar), Origin: ORIGIN } });
    check("logout without CSRF token -> 403", out.status === 403, String(out.status));
    out = await fetch(`${WEB}/api/auth/logout`, { method: "POST", headers: { Cookie: cookieHeader(jar), Origin: ORIGIN, "X-CSRF-Token": decodeURIComponent(jar.pp_csrf) } });
    check("logout with CSRF token -> 204", out.status === 204, String(out.status));
    const me = await fetch(`${WEB}/api/auth/me`, { headers: { Cookie: cookieHeader(jar) } });
    check("revoked session -> 401", me.status === 401, String(me.status));
    const after = await (await fetch(`${WEB}/`, { headers: { Cookie: cookieHeader(jar) } })).text();
    check("revoked session does not render the shell", !after.includes(fullName) && after.includes("/login"));
  }
}

// 5. A forged session cookie gets past the optimistic proxy but not the backend check.
const forged = await (await fetch(`${WEB}/`, { headers: { Cookie: "pp_session=forged" } })).text();
check("forged cookie does not render the shell", !forged.includes('data-testid="current-user"') && forged.includes("/login"));

console.log(failures ? `\n${failures} check(s) FAILED` : "\nAll smoke checks passed");
process.exit(failures ? 1 : 0);
