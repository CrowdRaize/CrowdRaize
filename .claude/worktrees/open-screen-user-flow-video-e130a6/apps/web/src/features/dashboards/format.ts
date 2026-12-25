import type { FundingPoint, MoneyMap } from "./types";

/** CrowdRaise is USD only, so a money map is read at its USD key. Minor units (cents) in, whole-dollar text out. */
export const usdOf = (m: MoneyMap | undefined) => m?.USD ?? 0;
const WHOLE = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
export const dollars = (minor: number) => WHOLE.format(Math.round(minor / 100));
export const dollarsExact = (minor: number) => new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(minor / 100);
/** "$1.2M" style for axis ticks. */
export function compactDollars(minor: number): string {
  const d = minor / 100;
  if (d >= 1_000_000) return `$${+(d / 1_000_000).toFixed(1)}M`;
  if (d >= 1_000) return `$${+(d / 1_000).toFixed(0)}K`;
  return `$${Math.round(d)}`;
}

export const shortDate = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" }) : "No date");

/** Running total of USD payments by day, oldest first. The API sends the amount received on each day. */
export function cumulative(series: FundingPoint[]): { date: string; total: number }[] {
  let sum = 0;
  return series
    .filter((p) => p.currency === "USD")
    .sort((a, b) => a.date.localeCompare(b.date))
    .map((p) => ({ date: p.date, total: (sum += p.amount_minor) }));
}

/** A round axis ceiling above `max`: 1, 2, 2.5, 5 or 10 times a power of ten. */
export function niceCeil(max: number): number {
  if (max <= 0) return 100;
  const pow = 10 ** Math.floor(Math.log10(max));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * pow >= max) return m * pow;
  return 10 * pow;
}
