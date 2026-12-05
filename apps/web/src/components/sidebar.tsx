import type { NavItem } from "@/lib/navigation";
import { NavLink } from "./nav-link";

export function Sidebar({ items }: { items: NavItem[] }) {
  const sections = [...new Set(items.map((i) => i.section))];
  return (
    <nav aria-label="Main" className="flex flex-col gap-3 p-3">
      {sections.map((section) => (
        <div key={section || "top"} className="flex flex-col gap-0.5">
          {section ? (
            <p className="px-3 pb-1 pt-1 text-[11px] font-semibold uppercase tracking-wide text-muted">{section}</p>
          ) : null}
          {items
            .filter((i) => i.section === section)
            .map((item) =>
              item.available ? (
                <NavLink key={item.href} href={item.href} label={item.label} />
              ) : (
                <span
                  key={item.href}
                  aria-disabled="true"
                  title="Planned for a later milestone"
                  className="flex items-center justify-between rounded-md px-3 py-1.5 text-sm text-muted"
                >
                  {item.label}
                  <span className="rounded bg-background px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide">
                    Soon
                  </span>
                </span>
              ),
            )}
        </div>
      ))}
    </nav>
  );
}
