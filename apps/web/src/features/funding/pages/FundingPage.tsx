import { Landmark } from "lucide-react";
import { Link } from "react-router";
import { Button } from "@/components/ui/Button";
import { ContractStatusBadge } from "@/features/contracts/components/StatusBadge";
import { useContracts } from "@/features/contracts/hooks";
import { dollars } from "@/features/dashboards/format";
import { LoadError, Loading } from "@/features/startups/components/LoadState";

const FUNDING: string[] = ["AWAITING_FUNDING", "PARTIALLY_FUNDED"];
const BEFORE_FUNDING: string[] = ["DRAFT", "PENDING_SIGNATURES"];

/** The investor's funding list: every signed contract, with the ones that still need a payment first. */
export function FundingPage() {
  const list = useContracts();
  const all = list.data?.pages.flatMap((p) => p.results) ?? [];
  const items = all.filter((c) => !BEFORE_FUNDING.includes(c.status)).sort((a, b) => Number(FUNDING.includes(b.status)) - Number(FUNDING.includes(a.status)));
  const due = items.filter((c) => FUNDING.includes(c.status)).length;
  return (
    <div className="flex flex-col gap-gutter-lg">
      <div>
        <h1 className="font-headline text-headline-md">Funding</h1>
        <p className="text-body-md text-on-surface-muted">Pay for your signed contracts by ACH bank debit and follow what is held for each startup.</p>
      </div>
      {list.isPending ? (
        <Loading label="Loading your contracts..." />
      ) : list.isError ? (
        <LoadError error={list.error} onRetry={() => list.refetch()} what="Your contracts" />
      ) : items.length === 0 ? (
        <section className="flex flex-col items-center gap-gutter-sm rounded-md border border-outline-variant bg-surface-card p-section text-center">
          <Landmark className="h-8 w-8 text-on-surface-muted" aria-hidden="true" />
          <h2 className="font-headline text-headline-sm">Nothing to fund yet</h2>
          <p className="max-w-[48ch] text-body-md text-on-surface-muted">Once both of you sign a contract, its payments appear here.</p>
        </section>
      ) : (
        <section className="overflow-hidden rounded-md border border-outline-variant bg-surface-card">
          <p className="px-gutter-lg py-gutter-md text-body-sm text-on-surface-muted" role="status">{due > 0 ? `${due} contract${due === 1 ? " needs" : "s need"} a payment.` : "All your payments are up to date."}</p>
          <div className="overflow-x-auto border-t border-outline-variant">
            <table className="w-full min-w-[640px] border-collapse text-left text-body-sm tabular-nums">
              <thead>
                <tr className="border-b border-outline-variant bg-surface font-label text-label-sm uppercase text-on-surface-muted">
                  <th scope="col" className="px-gutter-lg py-3">Startup</th><th scope="col" className="px-gutter-md py-3 text-right">Amount</th><th scope="col" className="px-gutter-md py-3">Status</th><th scope="col" className="px-gutter-lg py-3 text-right"><span className="sr-only">Action</span></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-outline-variant">
                {items.map((c) => (
                  <tr key={c.id}>
                    <td className="px-gutter-lg py-3"><p className="font-medium">{c.startup.name}</p><p className="text-on-surface-muted">{c.title}</p></td>
                    <td className="px-gutter-md py-3 text-right font-medium">{c.amount_minor === null ? "Not set" : dollars(c.amount_minor)}</td>
                    <td className="px-gutter-md py-3"><ContractStatusBadge status={c.status} /></td>
                    <td className="px-gutter-lg py-3 text-right"><Link to={`/contracts/${c.id}/funding`} className="inline-flex w-fit items-center gap-1 whitespace-nowrap rounded-md border border-primary px-gutter-md py-1.5 font-label text-label-md text-primary transition-colors hover:bg-primary hover:text-on-primary">{FUNDING.includes(c.status) ? "Pay now" : "View funding"} →</Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {list.hasNextPage && <div className="border-t border-outline-variant p-gutter-md text-center"><Button variant="secondary" className="w-auto" loading={list.isFetchingNextPage} loadingLabel="Loading..." onClick={() => list.fetchNextPage()}>Load more</Button></div>}
        </section>
      )}
    </div>
  );
}
