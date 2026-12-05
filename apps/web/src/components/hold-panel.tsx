"use client";

// BR07: an authorised review and the release are two separate decisions. The
// hold token ties each one to the exact hold state that was displayed.
import { useState } from "react";
import type { HoldCommandResult, HoldStatus } from "@/lib/api-types.gen";
import { Button, Confirm, ErrorBox, Field, FIELD, SuccessBox, useCommand, useResetOnHide } from "./command";

type Action = "authorise_release" | "keep_on_hold" | "release";

const STATE: Record<string, string> = {
  NOT_APPLICABLE: "No hold applies.",
  REVIEW_REQUIRED: "No authorised review has been recorded for this hold.",
  REVIEW_STALE: "A hold changed after the last review, so that review no longer applies. Review again.",
  KEPT_ON_HOLD: "Reviewed: the order is kept on hold.",
  RELEASE_AUTHORISED: "Release is authorised by a current review.",
  RELEASED: "Released following an authorised review.",
};

const QUESTION: Record<Action, [(so: string) => string, string]> = {
  authorise_release: [(so) => `Record a review that authorises release of ${so}?`, "Confirm authorisation"],
  keep_on_hold: [(so) => `Record a review that keeps ${so} on hold?`, "Confirm keep on hold"],
  release: [(so) => `Release ${so} from hold now?`, "Confirm release"],
};

export function HoldPanel({ soId, hold }: { soId: string; hold: HoldStatus }) {
  const { run, pending, error, clearError } = useCommand();
  const [reason, setReason] = useState("");
  const [confirm, setConfirm] = useState<Action | null>(null);
  const [done, setDone] = useState<string | null>(null);
  useResetOnHide(() => {
    setConfirm(null);
    setDone(null);
    clearError();
  });

  if (hold.review_state === "NOT_APPLICABLE" && !done && !error) return null;

  async function send(action: Action) {
    setDone(null);
    const base = `/api/sales-orders/${encodeURIComponent(soId)}`;
    const result = action === "release"
      ? await run<HoldCommandResult>(`${base}/release`, { hold_token: hold.hold_token })
      : await run<HoldCommandResult>(`${base}/hold-review`, { decision: action, reason: reason.trim(), hold_token: hold.hold_token });
    setConfirm(null);
    if (!result) return;
    setReason("");
    setDone(action === "release" ? `${result.so_id} was released. This does not dispatch or complete the order.` : `Review recorded for ${result.so_id}. Order status: ${result.status}.`);
  }

  function ask(action: Action) {
    clearError();
    setDone(null);
    setConfirm(action);
  }

  const tooShort = reason.trim().length < 10;

  return (
    <section data-testid="hold-panel" className="rounded-lg border border-border bg-surface">
      <div className="border-b border-border px-4 py-3">
        <h2 className="text-sm font-semibold">Hold review and release</h2>
        <p data-testid="review-state" data-state={hold.review_state} className="mt-0.5 text-xs text-muted">{STATE[hold.review_state] ?? hold.review_state}</p>
      </div>
      <div className="space-y-3 p-4">
        {done ? <SuccessBox>{done}</SuccessBox> : null}
        <ErrorBox error={error} />
        {hold.last_review_reason ? <p className="text-sm"><span className="text-muted">Last review reason:</span> {hold.last_review_reason}</p> : null}
        {!hold.can_review && !hold.release_available ? (
          <p className="text-sm text-muted">Hold reviews and releases are limited to authorised Manager and Finance users.</p>
        ) : null}
        {hold.can_review ? (
          <Field label="Review reason" hint="10 to 500 characters. Recorded in the audit trail.">
            <textarea name="review-reason" rows={2} maxLength={500} value={reason} disabled={pending} onChange={(e) => { setReason(e.target.value); setConfirm(null); }} className={FIELD} />
          </Field>
        ) : null}
        {confirm ? (
          <Confirm question={QUESTION[confirm][0](soId)} confirmLabel={QUESTION[confirm][1]} pending={pending} onConfirm={() => send(confirm)} onCancel={() => setConfirm(null)} />
        ) : (
          <div className="flex flex-wrap gap-2">
            {hold.can_review ? (
              <>
                <Button data-testid="authorise-release" disabled={pending || tooShort} onClick={() => ask("authorise_release")}>Authorise release</Button>
                <Button data-testid="keep-on-hold" tone="secondary" disabled={pending || tooShort} onClick={() => ask("keep_on_hold")}>Keep on hold</Button>
              </>
            ) : null}
            {hold.release_available ? (
              <Button data-testid="release" tone="danger" disabled={pending} onClick={() => ask("release")}>Release order</Button>
            ) : null}
          </div>
        )}
      </div>
    </section>
  );
}
