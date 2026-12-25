/** Money is integer cents in USD. These helpers never use floating point to parse input. */

const USD = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 });

export const formatUsd = (minor: number | null | undefined): string => (minor === null || minor === undefined ? "Not set" : USD.format(minor / 100));

/** "8,000,000", "$8000000.5" -> cents. Returns null when it is not a valid positive amount with at most 2 decimals. */
export function parseUsdToMinor(input: string): number | null {
  const m = /^(\d{1,12})(?:\.(\d{1,2}))?$/.exec(input.trim().replace(/^\$/, "").replace(/,/g, ""));
  if (!m) return null;
  const minor = Number(m[1]) * 100 + Number((m[2] ?? "").padEnd(2, "0") || "0");
  return minor > 0 && Number.isSafeInteger(minor) ? minor : null;
}

/** 800000000 -> "8000000.00" for an input's default value. */
export const minorToInput = (minor: number): string => `${Math.trunc(minor / 100)}.${String(minor % 100).padStart(2, "0")}`;

/** "10", "10.5", "10.55" -> "10.50"-style string with 2 decimals, or null. Range (0, 100]. */
export function normalizePct(input: string): string | null {
  const m = /^(\d{1,3})(?:\.(\d{1,2}))?$/.exec(input.trim().replace(/%$/, ""));
  if (!m) return null;
  const out = `${Number(m[1])}.${(m[2] ?? "").padEnd(2, "0") || "00"}`;
  const n = Number(out);
  return n > 0 && n <= 100 ? out : null;
}
