// Server-side calls to the FastAPI backend, forwarding the browser's cookies.
// Used only from Server Components (never imported by client components).
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";
import type { CurrentUser } from "./types";

const API = (process.env.API_INTERNAL_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");

async function cookieHeader(): Promise<string> {
  return (await cookies())
    .getAll()
    .map((c) => `${c.name}=${encodeURIComponent(c.value)}`)
    .join("; ");
}

/** The authenticated user, validated by the backend on every request.
 *  Redirects to /login when the session is missing, expired or revoked.
 *  Every page / server action that shows protected data must call this itself:
 *  layouts are not re-run on client navigation. Deduplicated per request. */
export const getCurrentUser = cache(async function getCurrentUser(): Promise<CurrentUser> {
  const res = await fetch(`${API}/api/auth/me`, {
    headers: { Cookie: await cookieHeader(), Accept: "application/json" },
    cache: "no-store",
  });
  if (res.status === 401) redirect("/login");
  if (!res.ok) throw new Error(`Unable to load the current user (HTTP ${res.status})`);
  return ((await res.json()) as { user: CurrentUser }).user;
});

export type Readiness = {
  status: string;
  database?: { reachable: boolean; schema_revision: string };
  ollama?: { reachable: boolean; model: string; model_installed: boolean | null };
};

export async function getReadiness(): Promise<Readiness | null> {
  try {
    const res = await fetch(`${API}/api/health/ready`, { cache: "no-store" });
    return (await res.json()) as Readiness;
  } catch {
    return null;
  }
}

export type ApiResult<T> =
  | { ok: true; data: T }
  | { ok: false; status: number; code: string; message: string; correlationId?: string };

/** GET a backend resource as the signed-in user (cookies forwarded, never cached).
 *  The backend performs every permission check; 401 sends the user to /login,
 *  403/404 and other errors are returned for the page to render. */
export async function apiGet<T>(path: string): Promise<ApiResult<T>> {
  let res: Response;
  try {
    res = await fetch(`${API}${path}`, {
      headers: { Cookie: await cookieHeader(), Accept: "application/json" },
      cache: "no-store",
    });
  } catch {
    return { ok: false, status: 503, code: "API_UNREACHABLE", message: "The API could not be reached." };
  }
  if (res.status === 401) redirect("/login");
  if (res.ok) return { ok: true, data: (await res.json()) as T };
  let body: { error?: { code?: string; message?: string; correlation_id?: string } } = {};
  try {
    body = await res.json();
  } catch {
    /* non-JSON error */
  }
  return {
    ok: false,
    status: res.status,
    code: body.error?.code ?? `HTTP_${res.status}`,
    message: body.error?.message ?? `Request failed (HTTP ${res.status})`,
    correlationId: body.error?.correlation_id,
  };
}

/** Build a query string from defined, non-empty values. */
export function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "" && v !== false) sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}
