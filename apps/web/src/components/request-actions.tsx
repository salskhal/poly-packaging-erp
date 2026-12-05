"use client";

// Approve / reject / cancel for one purchase request. Visibility follows the
// server's `actions`; the server re-checks eligibility on every decision.
import Link from "next/link";
import { useState } from "react";
import type { DecisionResult, PurchaseRequestActions, PurchaseRequestResult } from "@/lib/api-types.gen";
import { Button, Confirm, ErrorBox, Field, FIELD, SuccessBox, useCommand, useResetOnHide } from "./command";

export function RequestActions({ prId, version, actions }: { prId: string; version: number; actions: PurchaseRequestActions }) {
  const { run, pending, error, clearError } = useCommand();
  const [comment, setComment] = useState("");
  const [reason, setReason] = useState("");
  const [confirm, setConfirm] = useState<"approve" | "reject" | "cancel" | null>(null);
  const [done, setDone] = useState<{ text: string; po?: string | null } | null>(null);
  useResetOnHide(() => {
    setConfirm(null);
    setDone(null);
    clearError();
  });

  async function decide(decision: "approve" | "reject") {
    setDone(null);
    const r = await run<DecisionResult>(`/api/approvals/${actions.decidable_step_id}/decision`, {
      decision,
      comment: comment.trim() || null,
      expected_version: version,
    });
    setConfirm(null);
    if (!r) return;
    setComment("");
    let text = `Decision recorded. ${r.pr_id} is now "${r.pr_status}".`;
    if (r.next_approver) text += ` Next approver: ${r.next_approver.name}.`;
    if (r.blocked_reason) text += ` ${r.blocked_reason}`;
    setDone({ text, po: r.purchase_order_id });
  }

  async function cancel() {
    setDone(null);
    const r = await run<PurchaseRequestResult>(`/api/purchase-requests/${encodeURIComponent(prId)}/cancel`, {
      reason: reason.trim(),
      expected_version: version,
    });
    setConfirm(null);
    if (!r) return;
    setReason("");
    setDone({ text: `${r.pr_id} was cancelled.` });
  }

  const decidable = actions.decidable_step_id !== null;
  const blockers = actions.approval_blockers;
  if (!decidable && !actions.can_cancel && !done && !error) return null;

  return (
    <section data-testid="request-actions" className="rounded-lg border border-border bg-surface">
      <div className="border-b border-border px-4 py-3">
        <h2 className="text-sm font-semibold">Actions</h2>
        <p className="mt-0.5 text-xs text-muted">Eligibility and the current state are re-checked by the server when you submit.</p>
      </div>
      <div className="space-y-3 p-4">
        {done ? (
          <SuccessBox>
            {done.text}
            {done.po ? (
              <> Purchase order <Link className="font-semibold underline" href={`/purchase-orders/${done.po}`}>{done.po}</Link> was created.</>
            ) : null}
          </SuccessBox>
        ) : null}
        <ErrorBox error={error} />
        {decidable ? (
          <div className="space-y-3">
            {blockers.length > 0 ? (
              <div data-testid="blockers" className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
                <p className="font-semibold">This request cannot be approved at present (you may still reject it)</p>
                <ul className="mt-1 list-disc pl-5">{blockers.map((b) => <li key={b.code + b.message}>{b.message}</li>)}</ul>
              </div>
            ) : null}
            <Field label="Decision comment" hint="Required to reject, optional to approve. Up to 500 characters.">
              <textarea name="comment" rows={2} maxLength={500} value={comment} disabled={pending} onChange={(e) => { setComment(e.target.value); setConfirm(null); }} className={FIELD} />
            </Field>
            {confirm === "approve" || confirm === "reject" ? (
              <Confirm
                question={confirm === "approve" ? `Approve your stage of ${prId}? This cannot be undone; the final approval creates a purchase order.` : `Reject ${prId}? Remaining stages are cancelled and no purchase order is created.`}
                confirmLabel={confirm === "approve" ? "Confirm approval" : "Confirm rejection"}
                tone={confirm === "approve" ? "primary" : "danger"}
                pending={pending}
                onConfirm={() => decide(confirm)}
                onCancel={() => setConfirm(null)}
              />
            ) : (
              <div className="flex gap-2">
                <Button data-testid="approve" disabled={pending || blockers.length > 0} onClick={() => { clearError(); setConfirm("approve"); }}>Approve</Button>
                <Button data-testid="reject" tone="danger" disabled={pending || !comment.trim()} title={comment.trim() ? undefined : "Enter a comment to reject"} onClick={() => { clearError(); setConfirm("reject"); }}>Reject</Button>
              </div>
            )}
          </div>
        ) : null}
        {actions.can_cancel ? (
          <details className="text-sm">
            <summary className="cursor-pointer font-medium">Cancel this request</summary>
            <div className="mt-2 space-y-2">
              <Field label="Cancellation reason" hint="3 to 500 characters.">
                <input name="reason" maxLength={500} value={reason} disabled={pending} onChange={(e) => { setReason(e.target.value); setConfirm(null); }} className={FIELD} />
              </Field>
              {confirm === "cancel" ? (
                <Confirm question={`Cancel ${prId}?`} confirmLabel="Confirm cancellation" tone="danger" pending={pending} onConfirm={cancel} onCancel={() => setConfirm(null)} />
              ) : (
                <Button data-testid="cancel-request" tone="secondary" disabled={pending || reason.trim().length < 3} onClick={() => { clearError(); setConfirm("cancel"); }}>Cancel request</Button>
              )}
            </div>
          </details>
        ) : null}
      </div>
    </section>
  );
}
