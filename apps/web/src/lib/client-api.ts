// Browser-side helpers. Requests go to same-origin /api/* (proxied to FastAPI).
import type { ApiError } from "./types";

export function readCookie(name: string): string | null {
  const match = document.cookie.split("; ").find((c) => c.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.slice(name.length + 1)) : null;
}

/** State-changing request: echoes the CSRF token the backend issued at login.
 *  Business commands also pass the idempotency key identifying this submission. */
export async function apiPost(path: string, body?: unknown, idempotencyKey?: string): Promise<Response> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const csrf = readCookie("pp_csrf");
  if (csrf) headers["X-CSRF-Token"] = csrf;
  return fetch(path, {
    method: "POST",
    credentials: "same-origin",
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export async function errorMessage(res: Response, fallback: string): Promise<string> {
  try {
    const data = (await res.json()) as ApiError;
    return data.error?.message ?? fallback;
  } catch {
    return fallback;
  }
}
