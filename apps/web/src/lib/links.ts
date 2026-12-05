const ROUTES: Record<string, string> = {
  purchase_request: "/purchase-requests",
  purchase_order: "/purchase-orders",
  sales_order: "/sales-orders",
  inventory_balance: "/inventory",
};

/** Page for a business record referenced by a notification, movement or audit event. */
export function entityHref(type: string | null | undefined, id: string | null | undefined): string | null {
  const base = type ? ROUTES[type] : undefined;
  return base && id ? `${base}/${encodeURIComponent(id)}` : null;
}
