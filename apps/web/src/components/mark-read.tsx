"use client";

import { Button, ErrorBox, useCommand } from "./command";

export function MarkRead({ id }: { id: number }) {
  const { run, pending, error } = useCommand();
  return (
    <div className="space-y-1">
      <Button tone="secondary" data-testid="mark-read" disabled={pending} onClick={() => run(`/api/notifications/${id}/read`, undefined, { idempotent: false })}>
        {pending ? "Saving…" : "Mark as read"}
      </Button>
      <ErrorBox error={error} />
    </div>
  );
}
