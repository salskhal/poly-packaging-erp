// URL-driven search and filters (GET form; works without client JavaScript).
import Form from "next/form";
import Link from "next/link";

export type FilterOption = { value: string; label: string };
export type FilterSelect = { name: string; label: string; options: FilterOption[] };
export type FilterToggle = { name: string; label: string };

export function FilterBar({
  action,
  values,
  search,
  selects = [],
  toggles = [],
}: {
  action: string;
  values: Record<string, string | undefined>;
  search?: string;
  selects?: FilterSelect[];
  toggles?: FilterToggle[];
}) {
  const active = Object.values(values).some(Boolean);
  return (
    <Form action={action} className="mb-4 flex flex-wrap items-end gap-3 rounded-lg border border-border bg-surface p-3 text-sm">
      {search ? (
        <label className="flex flex-col gap-1">
          <span className="text-xs font-medium text-muted">Search</span>
          <input
            name="q"
            defaultValue={values.q ?? ""}
            placeholder={search}
            maxLength={100}
            className="w-64 rounded-md border border-border px-2 py-1.5"
          />
        </label>
      ) : null}
      {selects.map((s) => (
        <label key={s.name} className="flex flex-col gap-1">
          <span className="text-xs font-medium text-muted">{s.label}</span>
          <select name={s.name} defaultValue={values[s.name] ?? ""} className="rounded-md border border-border px-2 py-1.5">
            <option value="">All</option>
            {s.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
      ))}
      {toggles.map((t) => (
        <label key={t.name} className="flex items-center gap-2 pb-1.5">
          <input type="checkbox" name={t.name} value="true" defaultChecked={values[t.name] === "true"} />
          <span>{t.label}</span>
        </label>
      ))}
      <button type="submit" className="rounded-md bg-brand px-3 py-1.5 font-medium text-white hover:bg-brand-strong">
        Apply
      </button>
      {active ? (
        <Link href={action} className="pb-1.5 text-muted hover:underline">
          Clear
        </Link>
      ) : null}
    </Form>
  );
}

/** Normalise Next.js searchParams into single string values. */
export function pickParams(sp: Record<string, string | string[] | undefined>, names: string[]): Record<string, string | undefined> {
  const out: Record<string, string | undefined> = {};
  for (const n of names) {
    const v = sp[n];
    out[n] = Array.isArray(v) ? v[0] : v;
  }
  return out;
}
