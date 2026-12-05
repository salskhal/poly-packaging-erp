// Role-aware navigation. Usability only: the backend enforces every permission,
// and every page fetches its own data with the user's session.
export type NavItem = {
  label: string;
  href: string;
  section: string;
  permission?: string;
  available: boolean; // false = planned for a later milestone
};

export const NAV_ITEMS: NavItem[] = [
  { label: "Overview", href: "/", section: "", available: true },
  { label: "Notifications", href: "/notifications", section: "", available: true },
  { label: "Inventory", href: "/inventory", section: "Operations", permission: "inventory:read", available: true },
  { label: "Raw materials", href: "/raw-materials", section: "Operations", permission: "catalog:read", available: true },
  { label: "Products", href: "/products", section: "Operations", permission: "catalog:read", available: true },
  { label: "Production orders", href: "/production-orders", section: "Operations", permission: "production:read", available: true },
  // Everyone may see their own requests; the server scopes the list.
  { label: "Purchase requests", href: "/purchase-requests", section: "Procurement", available: true },
  { label: "Approvals", href: "/approvals", section: "Procurement", permission: "approval:decide", available: true },
  { label: "Purchase orders", href: "/purchase-orders", section: "Procurement", permission: "po:read", available: true },
  { label: "Vendors", href: "/vendors", section: "Procurement", permission: "catalog:read", available: true },
  { label: "Sales orders", href: "/sales-orders", section: "Sales", permission: "sales:read", available: true },
  { label: "Customers", href: "/customers", section: "Sales", permission: "catalog:read", available: true },
  { label: "Receivables", href: "/receivables", section: "Finance", permission: "finance:read", available: true },
  { label: "Employees", href: "/employees", section: "Organisation", permission: "employee:read", available: true },
  { label: "Audit trail", href: "/audit", section: "Organisation", permission: "audit:read_all", available: true },
  { label: "Documents", href: "/documents", section: "Later milestones", permission: "docs:read", available: false },
  { label: "Assistant", href: "/assistant", section: "Later milestones", permission: "assistant:use", available: false },
  { label: "Administration", href: "/admin", section: "Later milestones", permission: "admin:users", available: false },
];

export function navFor(permissions: string[]): NavItem[] {
  const granted = new Set(permissions);
  return NAV_ITEMS.filter((item) => !item.permission || granted.has(item.permission));
}

export const ROLE_LABELS: Record<string, string> = {
  EMPLOYEE: "Employee",
  MANAGER: "Manager",
  FINANCE: "Finance",
  ADMIN: "Administrator",
  SENIOR_APPROVER: "Senior approver",
};
