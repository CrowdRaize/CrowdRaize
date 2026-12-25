import { formatUsd, parseUsdToMinor, minorToInput } from "@/features/startups/money";
import type { DealStatus } from "./types";

/**
 * How each term is typed, mirroring `deals/terms.py` (`TERM_SPECS`). Money terms are integer minor units (cents);
 * percentages are 2-decimal strings; the row terms are lists the server validates for order and totals.
 */
export type TermKind = "choice" | "money" | "pct" | "int" | "bool" | "text" | "state" | "phases" | "milestones" | "list";

export const INSTRUMENT_LABEL: Record<string, string> = { equity: "Equity", safe: "SAFE", convertible_note: "Convertible note", revenue_share: "Revenue share" };

export const TERM_KIND: Record<string, { kind: TermKind; options?: Record<string, string> }> = {
  instrument: { kind: "choice", options: INSTRUMENT_LABEL },
  investment_amount: { kind: "money" },
  currency: { kind: "choice", options: { USD: "USD" } },
  pre_money_valuation: { kind: "money" },
  equity_pct: { kind: "pct" },
  valuation_cap: { kind: "money" },
  discount_pct: { kind: "pct" },
  profit_share_pct: { kind: "pct" },
  funding_mode: { kind: "choice", options: { lump_sum: "Lump sum", phased: "Phased" } },
  funding_phases: { kind: "phases" },
  milestones: { kind: "milestones" },
  distribution_frequency: { kind: "choice", options: { monthly: "Monthly", quarterly: "Quarterly", annually: "Annually" } },
  distribution_ratio_pct: { kind: "pct" },
  board_seat: { kind: "bool" },
  information_rights: { kind: "bool" },
  pro_rata_rights: { kind: "bool" },
  liquidation_preference: { kind: "pct" },
  vesting: { kind: "text" },
  cooling_off_days: { kind: "int" },
  governing_law: { kind: "state" },
  other_terms: { kind: "list" },
};

/** Money-typed terms and percentages as the room shows them. */
export function displayTerm(key: string, value: unknown): string {
  const spec = TERM_KIND[key];
  if (value === null || value === undefined) return "Not set";
  switch (spec?.kind) {
    case "money":
      return formatUsd(Number(value));
    case "pct":
      return `${value}%`;
    case "bool":
      return value ? "Yes" : "No";
    case "choice":
      return spec.options?.[String(value)] ?? String(value);
    case "int":
      return key === "cooling_off_days" ? `${value} days` : String(value);
    case "phases":
      return Array.isArray(value) ? `${value.length} payment${value.length === 1 ? "" : "s"}` : "Not set";
    case "milestones":
      return Array.isArray(value) ? `${value.length} milestone${value.length === 1 ? "" : "s"}` : "Not set";
    case "list":
      return Array.isArray(value) ? `${value.length} item${value.length === 1 ? "" : "s"}` : "Not set";
    default:
      return String(value);
  }
}

/** Plain-text form of a typed input to the JSON the API takes; `null` when the input is not valid yet. */
export function parseTermInput(kind: TermKind, raw: string): unknown {
  const text = raw.trim();
  switch (kind) {
    case "money":
      return parseUsdToMinor(text);
    case "pct":
      return /^\d{1,3}(\.\d{1,2})?$/.test(text) ? text : null;
    case "int":
      return /^\d{1,6}$/.test(text) ? Number(text) : null;
    case "bool":
      return text === "true" ? true : text === "false" ? false : null;
    case "state":
      return /^[A-Za-z]{2}$/.test(text) ? text.toUpperCase() : null;
    case "choice":
    case "text":
      return text || null;
    default:
      return null;
  }
}

/** The value a term's input starts with when editing. */
export function inputFromTerm(kind: TermKind, value: unknown): string {
  if (value === null || value === undefined) return "";
  if (kind === "money") return minorToInput(Number(value));
  return String(value);
}

export const STATUS_LABEL: Record<DealStatus, string> = {
  open: "Negotiating",
  summary_pending: "Summary pending",
  agreed: "Agreed",
  contracting: "Contracting",
  contracted: "Contracted",
  abandoned: "Abandoned",
};

export const STATUS_TONE: Record<DealStatus, string> = {
  open: "bg-warning-container text-on-warning-container",
  summary_pending: "bg-primary-container text-on-primary-container",
  agreed: "bg-success-container text-on-success-container",
  contracting: "bg-primary-container text-on-primary-container",
  contracted: "bg-success-container text-on-success-container",
  abandoned: "bg-surface-muted text-on-surface-muted",
};

export const TERM_STATE_LABEL = { pending: "Proposed", under_discussion: "Under discussion", confirmed: "Confirmed" } as const;

/** Labels as the server names them (`deals/terms.py`), for terms that are not in the room yet. */
export const TERM_LABEL: Record<string, string> = {
  instrument: "Instrument",
  investment_amount: "Investment amount",
  currency: "Currency",
  pre_money_valuation: "Pre-money valuation",
  equity_pct: "Equity offered",
  valuation_cap: "Valuation cap",
  discount_pct: "Discount",
  profit_share_pct: "Profit share",
  funding_mode: "Funding mode",
  funding_phases: "Funding phases",
  milestones: "Milestones",
  distribution_frequency: "Distribution frequency",
  distribution_ratio_pct: "Distribution ratio",
  board_seat: "Board seat",
  information_rights: "Information rights",
  pro_rata_rights: "Pro rata rights",
  liquidation_preference: "Liquidation preference",
  vesting: "Vesting",
  cooling_off_days: "Cooling-off period (days)",
  governing_law: "Governing law",
  other_terms: "Other terms",
};
export const termLabel = (key: string) => TERM_LABEL[key] ?? key.replace(/_/g, " ");
