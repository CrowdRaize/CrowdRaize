import { Button } from "@/components/ui/Button";
import { dollarsExact } from "@/features/dashboards/format";
import { formatDate } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { useStatement } from "../hooks";
import { Amount, DidNotLoad } from "./Bits";

const th = "py-2 font-label text-label-sm uppercase text-on-surface-muted";

/** Where the contract's money went, from the ledger. The totals come from the newest page. */
export function StatementPanel({ contractId }: { contractId: string }) {
  const q = useStatement(contractId);
  const s = q.data?.pages[0];
  const entries = q.data?.pages.flatMap((p) => p.entries.results) ?? [];
  return (
    <section id="statement" aria-label="Statement" className="flex flex-col gap-gutter-md border-t border-outline-variant pt-gutter-md">
      <div>
        <h2 className="font-title text-title-md">Statement</h2>
        {s && <p className="text-body-sm text-on-surface-muted">{s.final ? `Final figures, taken when the contract was completed on ${formatDate(s.generated_at)}.` : "All money in and out of this contract so far."}</p>}
      </div>
      {q.isPending ? (
        <Loading label="Loading the statement..." />
      ) : !s ? (
        <DidNotLoad error={q.error} onRetry={q.refetch} />
      ) : (
        <>
          <dl className="grid grid-cols-1 gap-x-gutter-lg text-body-sm tabular-nums sm:grid-cols-2">
            <Amount label="Paid in" value={dollarsExact(s.funded_minor)} />
            <Amount label="Held now" value={dollarsExact(s.held_balance_minor)} strong />
            <Amount label="Released, before fees" value={dollarsExact(s.released_gross_minor)} />
            <Amount label="Founder fees" value={dollarsExact(s.fees.founder_minor)} />
            <Amount label="Paid out to the founder" value={dollarsExact(s.paid_out_minor)} />
            <Amount label="Refunded" value={dollarsExact(s.refunded_minor)} />
            {s.fees.investor_minor !== null && <Amount label="Investor fees" value={dollarsExact(s.fees.investor_minor)} />}
            {Boolean(s.fees.investor_refunded_minor) && <Amount label="Investor fees refunded" value={dollarsExact(s.fees.investor_refunded_minor!)} />}
            {s.distributions_minor > 0 && <Amount label="Distributions" value={dollarsExact(s.distributions_minor)} />}
          </dl>
          {entries.length === 0 ? (
            <p className="text-body-sm text-on-surface-muted">No money has moved yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[420px] border-collapse text-left text-body-sm tabular-nums">
                <thead><tr className="border-b border-outline-variant"><th scope="col" className={th}>Date</th><th scope="col" className={th}>Entry</th><th scope="col" className={`${th} text-right`}>Amount</th></tr></thead>
                <tbody className="divide-y divide-outline-variant">
                  {entries.map((e) => (
                    <tr key={e.entry_id}><td className="whitespace-nowrap py-2 pr-gutter-md text-on-surface-muted">{formatDate(e.created_at)}</td><td className="py-2 pr-gutter-md">{e.label}</td><td className="py-2 text-right">{dollarsExact(e.amount_minor)}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {q.isFetchNextPageError && <DidNotLoad error={q.error} onRetry={q.fetchNextPage} />}
          {q.hasNextPage && <Button variant="secondary" className="w-auto self-start" loading={q.isFetchingNextPage} loadingLabel="Loading..." onClick={() => q.fetchNextPage()}>Load older entries</Button>}
        </>
      )}
    </section>
  );
}
