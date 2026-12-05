"use client";

// Purchase request form. Value, approval route and every rule come from the
// server preview (which saves nothing); submission is validated again.
import Link from "next/link";
import { useState } from "react";
import type { PurchaseRequestPreview, PurchaseRequestResult, RawMaterialOut, VendorOut } from "@/lib/api-types.gen";
import { formatAed, formatQty, titleCase } from "@/lib/format";
import { Button, ErrorBox, Field, FIELD, SuccessBox, useCommand, useResetOnHide } from "./command";

type Duplicate = { pr_id: string; basis: string };
const BASIS: Record<string, string> = {
  open_request: "an identical request is still open",
  within_24_hours: "an identical request was submitted in the last 24 hours",
};

const EMPTY = { material_id: "", vendor_id: "", quantity: "", priority: "Normal", notes: "" };

export function NewRequestForm({ materials, vendors }: { materials: RawMaterialOut[]; vendors: VendorOut[] }) {
  const [form, setForm] = useState(EMPTY);
  const [preview, setPreview] = useState<{ body: string; result: PurchaseRequestPreview } | null>(null);
  const [created, setCreated] = useState<PurchaseRequestResult | null>(null);
  const check = useCommand();
  const submit = useCommand();
  useResetOnHide(() => {
    setCreated(null);
    setPreview(null);
    check.clearError();
    submit.clearError();
  });

  const material = materials.find((m) => m.material_id === form.material_id);
  const body = {
    material_id: form.material_id,
    vendor_id: form.vendor_id,
    quantity: form.quantity.trim(),
    unit: material?.unit ?? "",
    priority: form.priority,
    notes: form.notes.trim() || null,
  };
  const fingerprint = JSON.stringify(body);
  const complete = Boolean(body.material_id && body.vendor_id && body.quantity);
  const current = preview?.body === fingerprint ? preview.result : null;
  const pending = check.pending || submit.pending;

  function set(name: keyof typeof EMPTY, value: string) {
    setForm((f) => ({ ...f, [name]: value }));
    setCreated(null);
    check.clearError();
    submit.clearError();
  }

  async function runPreview() {
    setCreated(null);
    submit.clearError();
    const result = await check.run<PurchaseRequestPreview>("/api/purchase-requests/preview", body, { idempotent: false, refresh: false });
    setPreview(result ? { body: fingerprint, result } : null);
  }

  async function onSubmit() {
    check.clearError();
    const result = await submit.run<PurchaseRequestResult>("/api/purchase-requests", body, { refresh: false });
    if (!result) return;
    setCreated(result);
    setPreview(null);
    setForm(EMPTY);
  }

  const duplicate = submit.error?.details?.duplicate as Duplicate | undefined;

  return (
    <div className="space-y-4">
      {created ? (
        <SuccessBox>
          <p className="font-semibold">
            Purchase request <Link data-testid="created-request" className="underline" href={`/purchase-requests/${created.pr_id}`}>{created.pr_id}</Link> was submitted: {created.status}.
          </p>
          <p>Server-calculated value: {created.total_value_aed ? formatAed(created.total_value_aed) : "restricted"}.</p>
          {created.status_reason ? <p>{created.status_reason}</p> : null}
        </SuccessBox>
      ) : null}
      <form
        className="space-y-4 rounded-lg border border-border bg-surface p-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (complete && !pending) void runPreview();
        }}
      >
        <div className="grid gap-4 md:grid-cols-2">
          <Field label="Raw material" hint={material?.preferred_vendor ? `Preferred vendor: ${material.preferred_vendor.id} · ${material.preferred_vendor.name}` : undefined}>
            <select name="material_id" value={form.material_id} disabled={pending} onChange={(e) => set("material_id", e.target.value)} className={FIELD}>
              <option value="">Select a material</option>
              {materials.map((m) => <option key={m.material_id} value={m.material_id}>{m.material_id} · {m.name} ({m.unit})</option>)}
            </select>
          </Field>
          <Field label="Vendor" hint="Inactive vendors are refused by the server (BR04).">
            <select name="vendor_id" value={form.vendor_id} disabled={pending} onChange={(e) => set("vendor_id", e.target.value)} className={FIELD}>
              <option value="">Select a vendor</option>
              {vendors.map((v) => <option key={v.vendor_id} value={v.vendor_id}>{v.vendor_id} · {v.name}{v.active ? "" : ` (${v.status})`}</option>)}
            </select>
          </Field>
          <Field label={`Quantity${material ? ` (${material.unit})` : ""}`} hint="The unit is fixed by the material.">
            <input name="quantity" inputMode="decimal" maxLength={18} value={form.quantity} disabled={pending} onChange={(e) => set("quantity", e.target.value)} className={FIELD} />
          </Field>
          <Field label="Priority">
            <select name="priority" value={form.priority} disabled={pending} onChange={(e) => set("priority", e.target.value)} className={FIELD}>
              {["Low", "Normal", "High", "Urgent"].map((p) => <option key={p}>{p}</option>)}
            </select>
          </Field>
        </div>
        <Field label="Notes (optional)">
          <textarea name="notes" rows={2} maxLength={1000} value={form.notes} disabled={pending} onChange={(e) => set("notes", e.target.value)} className={FIELD} />
        </Field>
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" data-testid="preview" tone="secondary" disabled={!complete || pending}>{check.pending ? "Checking…" : "Check and preview"}</Button>
          <Button data-testid="submit-request" disabled={!current?.can_submit || pending} onClick={onSubmit}>{submit.pending ? "Submitting…" : "Submit request"}</Button>
          {!current ? <span className="text-xs text-muted">Preview the current values before submitting.</span> : null}
        </div>
        <ErrorBox error={check.error} />
        <ErrorBox error={submit.error}>
          {duplicate ? (
            <p className="mt-1">
              Matching request: <Link className="font-semibold underline" href={`/purchase-requests/${duplicate.pr_id}`}>{duplicate.pr_id}</Link> ({BASIS[duplicate.basis] ?? duplicate.basis}).
            </p>
          ) : null}
        </ErrorBox>
      </form>
      {current ? <Preview p={current} /> : null}
    </div>
  );
}

function Preview({ p }: { p: PurchaseRequestPreview }) {
  return (
    <section data-testid="preview-result" className="space-y-3 rounded-lg border border-border bg-surface p-4 text-sm">
      <h2 className="font-semibold">Server preview (nothing has been saved)</h2>
      {p.issues.length > 0 ? (
        <div role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-red-800">
          <p className="font-semibold">This request cannot be submitted</p>
          <ul className="list-disc pl-5">{p.issues.map((i) => <li key={i.code + i.message}>{i.message}</li>)}</ul>
          {p.duplicate ? <p className="mt-1">See <Link className="font-semibold underline" href={`/purchase-requests/${p.duplicate.pr_id}`}>{p.duplicate.pr_id}</Link>.</p> : null}
        </div>
      ) : null}
      {p.warnings.length > 0 ? (
        <ul className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-amber-900">{p.warnings.map((w) => <li key={w.code + w.message}>{w.message}</li>)}</ul>
      ) : null}
      <p>
        Calculated value: <strong data-testid="preview-value">{p.total_value_aed ? formatAed(p.total_value_aed) : "—"}</strong>
        {p.unit_cost_aed ? ` (${formatQty(p.quantity, p.unit)} at ${formatAed(p.unit_cost_aed)} recorded unit cost)` : ""}
      </p>
      {p.availability ? <p className="text-muted">Stock on hand: {formatQty(p.availability.on_hand_quantity, p.availability.unit)}. {p.availability.explanation}</p> : null}
      {p.approval_stages.length > 0 ? (
        <div>
          <p className="font-medium">Required approvals</p>
          <ol className="mt-1 list-decimal pl-5">
            {p.approval_stages.map((s) => (
              <li key={s.sequence}>
                {titleCase(s.approval_level)}: {s.approver ? s.approver.name : <span className="text-red-700">no eligible approver</span>}
                {s.blocked_reason ? <span className="text-red-700"> – {s.blocked_reason}</span> : null}
              </li>
            ))}
          </ol>
        </div>
      ) : null}
      {p.would_be_blocked ? <p role="alert" className="font-medium text-amber-900">If submitted, this request will be recorded as “Approval Blocked” until an eligible approver is configured.</p> : null}
    </section>
  );
}
