// Display formatting. Decimal values arrive from the API as strings and are
// formatted as strings, so no AED amount or quantity passes through a float.

function groupThousands(int: string): string {
  return int.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

/** "4200.000" -> "4,200"; "0.6800" -> "0.68"; minFraction pads (money). */
export function formatDecimal(value: string, minFraction = 0): string {
  const negative = value.startsWith("-");
  const [int = "0", rawFrac = ""] = (negative ? value.slice(1) : value).split(".");
  let frac = rawFrac.replace(/0+$/, "");
  while (frac.length < minFraction) frac += "0";
  return `${negative ? "-" : ""}${groupThousands(int)}${frac ? `.${frac}` : ""}`;
}

export function formatAed(value: string): string {
  return `AED ${formatDecimal(value, 2)}`;
}

export function formatQty(value: string, unit?: string | null): string {
  return unit ? `${formatDecimal(value)} ${unit}` : formatDecimal(value);
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Business dates are calendar dates ("2026-12-05"): formatted without any time-zone shift. */
export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const [y, m, d] = iso.slice(0, 10).split("-");
  return `${d} ${MONTHS[Number(m) - 1]} ${y}`;
}

const DUBAI = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Dubai",
  day: "2-digit",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

/** Timestamps (UTC instants) are shown in the business time zone. */
export function formatDateTime(iso: string | null | undefined): string {
  return iso ? `${DUBAI.format(new Date(iso))} GST` : "—";
}

export function titleCase(code: string): string {
  return code
    .toLowerCase()
    .split("_")
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");
}
