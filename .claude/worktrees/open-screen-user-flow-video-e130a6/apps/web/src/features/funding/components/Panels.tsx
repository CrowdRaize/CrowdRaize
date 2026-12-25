import { cn } from "@/lib/cn";
import { formatDate } from "@/features/platform/format";
import { dollarsExact } from "@/features/dashboards/format";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { PHASE_LABEL, PHASE_TONE, REFUND_REASON } from "../constants";
import { useFees, useRefunds } from "../hooks";
import type { Phase } from "../types";
import type { Role } from "@/stores/auth";

const th = "px-gutter-lg py-3 font-label text-label-sm uppercase text-on-surface-muted";

export function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="p-gutter-lg">
      <dt className="font-label text-label-sm uppercase text-on-surface-muted">{label}</dt>
      <dd className="mt-1 font-headline text-headline-md tabular-nums">{value}</dd>
      {note && <p className="text-body-sm text-on-surface-muted">{note}</p>}
    </div>
  );
}

export function PhasesTable({ phases }: { phases: Phase[] }) {
  return (
    <section aria-labelledby="h-phases" className="overflow-hidden rounded-md border border-outline-variant bg-surface-card">
      <div className="px-gutter-lg py-gutter-md">
        <h2 id="h-phases" className="font-headline text-headline-sm">Payment schedule</h2>
        <p className="text-body-sm text-on-surface-muted">Each payment moves into the held account when the bank confirms it.</p>
      </div>
      {phases.length === 0 ? (
        <p className="border-t border-outline-variant px-gutter-lg py-gutter-md text-body-sm text-on-surface-muted">No payments are scheduled yet. They appear once the contract is signed.</p>
      ) : (
        <div className="overflow-x-auto border-t border-outline-variant">
          <table className="w-full min-w-[720px] border-collapse text-left text-body-sm tabular-nums">
            <thead>
              <tr className="border-b border-outline-variant bg-surface">
                <th scope="col" className={th}>Phase</th><th scope="col" className={cn(th, "text-right")}>Amount</th><th scope="col" className={cn(th, "text-right")}>Fee</th>
                <th scope="col" className={th}>Due</th><th scope="col" className={th}>Status</th><th scope="col" className={th}>Paid</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-outline-variant">
              {phases.map((p) => (
                <tr key={p.seq}>
                  <td className="px-gutter-lg py-3 font-medium">Phase {p.seq}</td>
                  <td className="px-gutter-lg py-3 text-right">{dollarsExact(p.amount_minor)}</td>
                  <td className="px-gutter-lg py-3 text-right text-on-surface-muted">{dollarsExact(p.investor_fee_minor)}</td>
                  <td className="px-gutter-lg py-3">{formatDate(p.due_at)}</td>
                  <td className="px-gutter-lg py-3">
                    <span className={cn("rounded-full px-2 py-0.5 font-label text-label-sm", PHASE_TONE[p.status])}>{PHASE_LABEL[p.status]}</span>
                    {p.refunded_minor > 0 && <span className="ml-1 text-on-surface-muted">{dollarsExact(p.refunded_minor)} refunded</span>}
                  </td>
                  <td className="px-gutter-lg py-3 text-on-surface-muted">{p.paid_at ? formatDate(p.paid_at) : "Not yet"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

/** What CrowdRaise charges: the investor sees the fee on each payment, the founder sees what is taken from each release. */
export function FeesPanel({ contractId, role }: { contractId: string; role: Role }) {
  const q = useFees(contractId);
  return (
    <section aria-labelledby="h-fees" className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg">
      <div>
        <h2 id="h-fees" className="font-headline text-headline-sm">Platform fees</h2>
        <p className="text-body-sm text-on-surface-muted">{q.data?.frozen ? "These rates are fixed for this contract." : "Rates can still change until the contract is sent for signature."}</p>
      </div>
      {q.isPending ? <Loading label="Loading fees..." /> : q.isError ? <LoadError error={q.error} onRetry={() => q.refetch()} what="The fee breakdown" /> : role === "investor" ? (
        <dl className="flex flex-col divide-y divide-outline-variant tabular-nums text-body-md">
          <div className="flex justify-between py-2"><dt className="text-on-surface-muted">Your platform fee</dt><dd>{q.data.platform_fee_investor_pct}% of each payment</dd></div>
          <div className="flex justify-between py-2"><dt className="text-on-surface-muted">Fees across all payments</dt><dd>{dollarsExact(q.data.investor_fees_minor)}</dd></div>
          <div className="flex justify-between py-2"><dt className="text-on-surface-muted">Fees paid so far</dt><dd>{dollarsExact(q.data.investor_fees_paid_minor)}</dd></div>
          {q.data.investor_fees_refunded_minor > 0 && <div className="flex justify-between py-2"><dt className="text-on-surface-muted">Fees refunded</dt><dd>{dollarsExact(q.data.investor_fees_refunded_minor)}</dd></div>}
        </dl>
      ) : (
        <>
          <dl className="flex flex-col divide-y divide-outline-variant tabular-nums text-body-md">
            <div className="flex justify-between py-2"><dt className="text-on-surface-muted">Fee on each release</dt><dd>{q.data.platform_fee_founder_pct}%</dd></div>
            <div className="flex justify-between py-2"><dt className="text-on-surface-muted">Fees taken so far</dt><dd>{dollarsExact(q.data.founder_fees_taken_minor)}</dd></div>
          </dl>
          {q.data.per_milestone.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[420px] border-collapse text-left text-body-sm tabular-nums">
                <thead><tr className="border-b border-outline-variant"><th scope="col" className="py-2 font-label text-label-sm uppercase text-on-surface-muted">Milestone</th><th scope="col" className="py-2 text-right font-label text-label-sm uppercase text-on-surface-muted">Release</th><th scope="col" className="py-2 text-right font-label text-label-sm uppercase text-on-surface-muted">Fee</th><th scope="col" className="py-2 text-right font-label text-label-sm uppercase text-on-surface-muted">You receive</th></tr></thead>
                <tbody className="divide-y divide-outline-variant">
                  {q.data.per_milestone.map((m) => (
                    <tr key={m.seq}><td className="py-2">Milestone {m.seq}</td><td className="py-2 text-right">{dollarsExact(m.release_amount_minor)}</td><td className="py-2 text-right text-on-surface-muted">{dollarsExact(m.fee_minor)}</td><td className="py-2 text-right font-medium">{dollarsExact(m.net_to_founder_minor)}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}

export function RefundsPanel({ contractId }: { contractId: string }) {
  const q = useRefunds(contractId);
  return (
    <section aria-labelledby="h-refunds" className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg">
      <h2 id="h-refunds" className="font-headline text-headline-sm">Refunds</h2>
      {q.isPending ? <Loading label="Loading refunds..." /> : q.isError ? <LoadError error={q.error} onRetry={() => q.refetch()} what="Refunds" /> : q.data.results.length === 0 ? (
        <p className="text-body-sm text-on-surface-muted">No refunds on this contract.</p>
      ) : (
        <ul className="divide-y divide-outline-variant">
          {q.data.results.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center justify-between gap-gutter-sm py-3 first:pt-0 last:pb-0">
              <div>
                <p className="font-medium">{REFUND_REASON[r.reason]}{r.phase_seq !== null && ` · Phase ${r.phase_seq}`}</p>
                <p className="text-body-sm text-on-surface-muted">{formatDate(r.created_at)}</p>
              </div>
              <div className="text-right tabular-nums">
                <p className="font-medium">{dollarsExact(r.total_refunded_minor ?? r.amount_minor)}</p>
                <p className={cn("font-label text-label-sm", r.status === "failed" ? "text-error" : "text-on-surface-muted")}>{r.status === "succeeded" ? "Refunded" : r.status === "pending" ? "In progress" : "Failed"}</p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
