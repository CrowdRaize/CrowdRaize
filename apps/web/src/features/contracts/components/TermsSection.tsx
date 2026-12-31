import { displayTerm, termLabel } from "@/features/deals/terms";
import { formatUsd } from "@/features/startups/money";
import { formatDate } from "@/features/platform/format";
import type { ContractDetail } from "../types";

type Row = Record<string, unknown>;
const rowsOf = (v: unknown): Row[] => (Array.isArray(v) ? (v as Row[]) : []);

/**
 * The confirmed deal terms the contract was built from (Stitch v2_14 sections 1 to 3). Money is minor units throughout.
 * Once the contract is signed, its live milestones replace the agreed list (`showMilestones` is false).
 */
export function TermsSection({ c, showMilestones }: { c: ContractDetail; showMilestones: boolean }) {
  const t = c.terms_snapshot;
  const phases = rowsOf(t.funding_phases);
  const milestones = rowsOf(t.milestones);
  const fees = t.fees as { investor_pct?: string; founder_pct?: string } | undefined;
  const scalar = Object.entries(t).filter(([k]) => !["funding_phases", "milestones", "fees", "other_terms"].includes(k));
  const other = Array.isArray(t.other_terms) ? (t.other_terms as string[]) : [];

  return (
    <div className="flex flex-col gap-gutter-lg">
      <section id="terms" aria-labelledby="h-terms">
        <h2 id="h-terms" className="font-headline text-headline-sm">1. Contract terms</h2>
        <dl className="mt-gutter-sm grid grid-cols-1 gap-x-gutter-lg sm:grid-cols-2">
          {scalar.map(([key, value]) => (
            <div key={key} className="flex justify-between gap-gutter-sm border-b border-outline-variant py-1 text-body-sm tabular-nums">
              <dt className="text-on-surface-muted">{termLabel(key)}</dt>
              <dd className="text-right font-label">{displayTerm(key, value)}</dd>
            </div>
          ))}
          {c.term_end_date && (
            <div className="flex justify-between gap-gutter-sm border-b border-outline-variant py-1 text-body-sm">
              <dt className="text-on-surface-muted">Term ends</dt>
              <dd className="font-label">{formatDate(c.term_end_date)}</dd>
            </div>
          )}
        </dl>
        {other.length > 0 && (
          <ul className="mt-gutter-sm list-disc pl-5 text-body-sm text-on-surface-muted">
            {other.map((o, i) => (
              <li key={i}>{o}</li>
            ))}
          </ul>
        )}
      </section>

      <section id="payments" aria-labelledby="h-payments" className="border-t border-outline-variant pt-gutter-md">
        <h2 id="h-payments" className="font-headline text-headline-sm">2. Payments</h2>
        <p className="mt-1 text-body-md text-on-surface-muted">
          {c.funding_mode === "phased" ? "Paid in phases" : "Paid in one payment"}, in {c.currency} by ACH bank debit.
          {fees?.investor_pct && ` The investor pays a ${fees.investor_pct}% platform fee on each payment.`}
        </p>
        {phases.length > 0 && (
          <ol className="mt-gutter-sm flex flex-col gap-1 text-body-sm tabular-nums">
            {phases.map((p) => (
              <li key={String(p.seq)} className="flex justify-between gap-gutter-sm border-b border-outline-variant py-1">
                <span>Payment {String(p.seq)} · due {formatDate(String(p.due_date))}</span>
                <span className="font-label">{formatUsd(Number(p.amount))}</span>
              </li>
            ))}
          </ol>
        )}
      </section>

      {showMilestones && <section id="milestones" aria-labelledby="h-milestones" className="border-t border-outline-variant pt-gutter-md">
        <h2 id="h-milestones" className="font-headline text-headline-sm">3. Milestones</h2>
        {milestones.length === 0 ? (
          <p className="mt-1 text-body-md text-on-surface-muted">No milestones are set on this contract.</p>
        ) : (
          <ol className="mt-gutter-sm flex flex-col gap-gutter-sm text-body-sm">
            {milestones.map((m) => (
              <li key={String(m.seq)} className="rounded border border-outline-variant bg-surface p-gutter-sm">
                <div className="flex justify-between gap-gutter-sm tabular-nums">
                  <span className="font-label">{String(m.seq)}. {String(m.title)}</span>
                  <span className="font-label">{formatUsd(Number(m.release_amount))}</span>
                </div>
                {Boolean(m.description) && <p className="text-on-surface-muted">{String(m.description)}</p>}
                <p className="text-label-sm text-on-surface-muted">Due {formatDate(String(m.due_date))}{fees?.founder_pct && ` · founder fee ${fees.founder_pct}% on release`}</p>
              </li>
            ))}
          </ol>
        )}
      </section>}
    </div>
  );
}
