"use client";

// One way to send every business command from the browser. The server decides
// everything; this only makes a submission safe to retry and reports the real outcome.
import { useRouter } from "next/navigation";
import { useLayoutEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { apiPost } from "@/lib/client-api";

export type CommandError = {
  status: number; // 0 = no response reached the browser
  code: string;
  message: string;
  details?: Record<string, unknown>;
  correlationId?: string;
};

const UNKNOWN_OUTCOME =
  "The outcome could not be confirmed. Retry from here without changing the form (the same submission is never applied twice), or check the record before entering it again.";

// Refusals that mean what is on screen is out of date.
const REFRESH_ON = new Set([
  "STALE_VERSION", "INVALID_STATE", "HOLD_STATE_CHANGED", "CONCURRENT_MODIFICATION",
  "OVER_RECEIPT", "PO_NOT_RECEIVABLE", "HOLD_REVIEW_REQUIRED", "ORDER_NOT_ON_HOLD",
  "RECEIPT_ALREADY_POSTED",
]);

async function readError(res: Response): Promise<CommandError> {
  let e: { code?: string; message?: string; details?: unknown; correlation_id?: string } = {};
  try {
    e = ((await res.json()) as { error?: typeof e }).error ?? {};
  } catch {
    /* non-JSON error */
  }
  let message = e.message ?? `Request failed (HTTP ${res.status}).`;
  if (e.code === "CSRF_FAILED") message = "Your security token is no longer valid. Reload the page, then sign in again if asked.";
  else if (res.status === 403) message = `Not permitted: ${message}`;
  else if (e.code === "VALIDATION_ERROR" && Array.isArray(e.details)) {
    const fields = (e.details as { loc?: unknown[]; msg?: string }[]).map((d) => `${String(d.loc?.at(-1) ?? "input")}: ${d.msg ?? "invalid"}`);
    message = `Please correct the form. ${fields.join("; ")}`;
  }
  if (res.status >= 500) message = `${message} ${UNKNOWN_OUTCOME}`;
  return {
    status: res.status,
    code: e.code ?? `HTTP_${res.status}`,
    message,
    details: e.details && !Array.isArray(e.details) ? (e.details as Record<string, unknown>) : undefined,
    correlationId: e.correlation_id,
  };
}

/** Pending/error state, a double-submission guard and an idempotency key that is
 *  reused while the same payload is retried and replaced once it has succeeded. */
export function useCommand() {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<CommandError | null>(null);
  const busy = useRef(false);
  const attempt = useRef<{ fingerprint: string; key: string } | null>(null);

  async function run<T>(path: string, body: unknown, options: { idempotent?: boolean; refresh?: boolean } = {}): Promise<T | null> {
    if (busy.current) return null;
    busy.current = true;
    setPending(true);
    setError(null);
    const { idempotent = true, refresh = true } = options;
    let key: string | undefined;
    if (idempotent) {
      const fingerprint = `${path} ${JSON.stringify(body)}`;
      if (attempt.current?.fingerprint !== fingerprint) attempt.current = { fingerprint, key: `web-${crypto.randomUUID()}` };
      key = attempt.current.key;
    }
    try {
      const res = await apiPost(path, body, key);
      if (res.status === 401) {
        window.location.replace("/login");
        return null;
      }
      if (!res.ok) {
        const failure = await readError(res);
        setError(failure);
        if (REFRESH_ON.has(failure.code)) router.refresh();
        return null;
      }
      const data = (await res.json()) as T;
      attempt.current = null;
      if (refresh) router.refresh();
      return data;
    } catch {
      setError({ status: 0, code: "NETWORK", message: `The server could not be reached. ${UNKNOWN_OUTCOME}` });
      return null;
    } finally {
      busy.current = false;
      setPending(false);
    }
  }

  return { run, pending, error, clearError: () => setError(null) };
}

/** Pages are kept alive between navigations: drop transient confirmations and
 *  success messages when this one is hidden. */
export function useResetOnHide(reset: () => void) {
  const latest = useRef(reset);
  useLayoutEffect(() => {
    latest.current = reset;
  });
  useLayoutEffect(() => () => latest.current(), []);
}

export function ErrorBox({ error, children }: { error: CommandError | null; children?: ReactNode }) {
  if (!error) return null;
  return (
    <div role="alert" data-testid="command-error" data-code={error.code} className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
      <p>{error.message}</p>
      {children}
      {error.correlationId ? <p className="mt-1 font-mono text-xs">Reference: {error.correlationId}</p> : null}
    </div>
  );
}

export function SuccessBox({ children }: { children: ReactNode }) {
  return (
    <div role="status" data-testid="command-success" className="rounded-md border border-green-200 bg-green-50 px-3 py-2 text-sm text-green-900">
      {children}
    </div>
  );
}

const BUTTON = {
  primary: "bg-brand text-white hover:bg-brand-strong",
  danger: "bg-red-700 text-white hover:bg-red-800",
  secondary: "border border-border bg-surface hover:bg-background",
};

export function Button({ tone = "primary", ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { tone?: keyof typeof BUTTON }) {
  return <button type="button" {...props} className={`rounded-md px-3 py-1.5 text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-50 ${BUTTON[tone]}`} />;
}

export const FIELD = "mt-1 w-full rounded-md border border-border bg-white px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand/20 disabled:bg-background";

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="block text-sm font-medium">
      {label}
      {children}
      {hint ? <span className="mt-1 block text-xs font-normal text-muted">{hint}</span> : null}
    </label>
  );
}

/** Second, explicit click before anything irreversible is sent. */
export function Confirm({ question, confirmLabel, tone = "primary", pending, onConfirm, onCancel }: {
  question: ReactNode;
  confirmLabel: string;
  tone?: "primary" | "danger";
  pending: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <div role="group" aria-label="Confirm action" className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-950">
      <div>{question}</div>
      <div className="mt-2 flex gap-2">
        <Button tone={tone} data-testid="confirm" disabled={pending} onClick={onConfirm}>
          {pending ? "Sending…" : confirmLabel}
        </Button>
        <Button tone="secondary" disabled={pending} onClick={onCancel}>
          Back
        </Button>
      </div>
    </div>
  );
}
