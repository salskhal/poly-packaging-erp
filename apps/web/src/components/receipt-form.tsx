"use client";

// Goods receipt entry. The server checks receiving scope, outstanding quantity,
// unit and destination again, and updates stock in the same transaction.
import { useState } from "react";
import type { ReceiptResult, ReceivingInfo } from "@/lib/api-types.gen";
import { formatQty } from "@/lib/format";
import { Button, Confirm, ErrorBox, Field, FIELD, SuccessBox, useCommand, useResetOnHide } from "./command";

export function ReceiptForm({ poId, unit, outstanding, receiving }: { poId: string; unit: string; outstanding: string | null; receiving: ReceivingInfo }) {
  const { run, pending, error, clearError } = useCommand();
  const [quantity, setQuantity] = useState("");
  const [destination, setDestination] = useState("");
  const [notes, setNotes] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [done, setDone] = useState<ReceiptResult | null>(null);
  useResetOnHide(() => {
    setConfirming(false);
    setDone(null);
    clearError();
  });

  const selected = receiving.destinations.find((d) => d.inventory_id === (destination || receiving.destinations[0]?.inventory_id));

  async function post() {
    setDone(null);
    const result = await run<ReceiptResult>(`/api/purchase-orders/${encodeURIComponent(poId)}/receipts`, {
      quantity: quantity.trim(),
      unit,
      inventory_id: selected?.inventory_id ?? "",
      notes: notes.trim() || null,
    });
    setConfirming(false);
    if (!result) return;
    setDone(result);
    setQuantity("");
    setNotes("");
  }

  function edit(apply: () => void) {
    apply();
    setConfirming(false);
    setDone(null);
    clearError();
  }

  return (
    <section data-testid="receipt-form" className="rounded-lg border border-border bg-surface">
      <div className="border-b border-border px-4 py-3">
        <h2 className="text-sm font-semibold">Record a goods receipt</h2>
        <p className="mt-0.5 text-xs text-muted">Stock increases only when a receipt is posted. Partial receipts are allowed; over-receipt is refused.</p>
      </div>
      <div className="space-y-3 p-4">
        {done ? (
          <SuccessBox>
            Receipt {done.receipt_id} posted: {formatQty(done.quantity, done.unit)} into {done.inventory_id}, new balance {formatQty(done.balance_after, done.unit)}. Order is {done.po_status}; outstanding {formatQty(done.outstanding_quantity, done.unit)}.
          </SuccessBox>
        ) : null}
        <ErrorBox error={error} />
        {!receiving.can_receive ? (
          <p data-testid="receipt-unavailable" className="text-sm text-muted">{receiving.reason ?? "A receipt cannot be posted for this order."}</p>
        ) : (
          <>
            <div className="grid gap-3 md:grid-cols-2">
              <Field label={`Quantity received (${unit})`} hint={outstanding ? `Outstanding: ${formatQty(outstanding, unit)}` : undefined}>
                <input name="quantity" inputMode="decimal" maxLength={18} value={quantity} disabled={pending} onChange={(e) => edit(() => setQuantity(e.target.value))} className={FIELD} />
              </Field>
              <Field label="Destination balance" hint={selected ? `Currently ${formatQty(selected.on_hand_quantity, selected.unit)}` : undefined}>
                <select name="inventory_id" value={selected?.inventory_id ?? ""} disabled={pending} onChange={(e) => edit(() => setDestination(e.target.value))} className={FIELD}>
                  {receiving.destinations.map((d) => <option key={d.inventory_id} value={d.inventory_id}>{d.inventory_id} · {d.warehouse}</option>)}
                </select>
              </Field>
            </div>
            <Field label="Notes (optional)">
              <input name="notes" maxLength={500} value={notes} disabled={pending} onChange={(e) => edit(() => setNotes(e.target.value))} className={FIELD} />
            </Field>
            {confirming ? (
              <Confirm question={`Post ${quantity.trim()} ${unit} into ${selected?.inventory_id} (${selected?.warehouse})? Receipts cannot be edited or deleted.`} confirmLabel="Confirm receipt" pending={pending} onConfirm={post} onCancel={() => setConfirming(false)} />
            ) : (
              <Button data-testid="post-receipt" disabled={pending || !quantity.trim() || !selected} onClick={() => { clearError(); setDone(null); setConfirming(true); }}>Post receipt</Button>
            )}
          </>
        )}
      </div>
    </section>
  );
}
