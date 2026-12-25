import { Handshake } from "lucide-react";
import { Link, useSearchParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { formatUsd } from "@/features/startups/money";
import { formatWhen } from "@/features/platform/format";
import { useAuthStore } from "@/stores/auth";
import { DealStatusBadge } from "../components/DealStatusBadge";
import { useDeals } from "../hooks";
import type { Deal } from "../types";

const ctaFor = (d: Deal) => (d.contract_id ? { label: "Open contract", to: `/contracts/${d.contract_id}` } : { label: "Open deal room", to: `/deals/${d.id}` });

/** Stitch v2_11: the deals pipeline. One row per deal, newest activity first (the API orders it). */
export function DealsPage() {
  const role = useAuthStore((s) => s.me?.role);
  const list = useDeals();
  const [params, setParams] = useSearchParams();
  const q = (params.get("q") ?? "").trim();
  const all = list.data?.pages.flatMap((p) => p.results) ?? [];
  const needle = q.toLowerCase();
  const items = needle ? all.filter((d) => `${d.startup.name} ${d.counterpart.full_name}`.toLowerCase().includes(needle)) : all;
  return (
    <div className="flex flex-col gap-gutter-lg">
      <div>
        <h1 className="font-headline text-headline-md">Deals</h1>
        <p className="text-body-md text-on-surface-muted">Negotiate terms in a private room with your counterparty, then confirm a summary to move to the contract.</p>
      </div>
      {q && (
        <p className="flex flex-wrap items-center gap-gutter-sm text-body-sm text-on-surface-muted" role="status">
          {items.length} deal{items.length === 1 ? "" : "s"} matching &ldquo;{q}&rdquo;
          <button type="button" onClick={() => setParams({})} className="font-label text-label-md text-primary hover:underline">Clear search</button>
        </p>
      )}
      {list.isPending ? (
        <Loading label="Loading your deals..." />
      ) : list.isError ? (
        <LoadError error={list.error} onRetry={() => list.refetch()} what="Your deals" />
      ) : items.length === 0 && q ? (
        <p className="rounded-md border border-outline-variant bg-surface-card p-gutter-lg text-body-md text-on-surface-muted">No deals match &ldquo;{q}&rdquo;. Search by startup name or the other person&rsquo;s name.</p>
      ) : items.length === 0 ? (
        <section className="flex flex-col items-center gap-gutter-sm rounded-md border border-outline-variant bg-surface-card p-section text-center shadow-card">
          <Handshake className="h-8 w-8 text-on-surface-muted" aria-hidden="true" />
          <h2 className="font-headline text-headline-sm">No deals yet</h2>
          <p className="max-w-[48ch] text-body-md text-on-surface-muted">
            {role === "investor" ? "Open a startup's pitch page and start a deal to begin negotiating." : "When an investor starts a deal on one of your published startups, it shows up here."}
          </p>
        </section>
      ) : (
        <section className="overflow-x-auto rounded-md border border-outline-variant bg-surface-card shadow-card">
          <table className="w-full min-w-[700px] border-collapse text-left tabular-nums">
            <thead className="border-b border-outline-variant bg-surface-muted">
              <tr>
                {["Startup", "Counterparty", "Status", "Last activity", ""].map((h, i) => (
                  <th key={i} scope="col" className="px-gutter-lg py-gutter-sm font-label text-label-md text-on-surface-muted">
                    {h || <span className="sr-only">Action</span>}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-outline-variant">
              {items.map((d) => {
                const cta = ctaFor(d);
                return (
                  <tr key={d.id}>
                    <td className="px-gutter-lg py-gutter-md">
                      <p className="font-title text-title-md">{d.startup.name}</p>
                      {d.latest_offer && (
                        <p className="font-label text-label-sm text-primary tabular-nums">
                          Offer: {formatUsd(d.latest_offer.investment_amount_minor)} for {d.latest_offer.equity_pct}% equity · {d.latest_offer.status}
                        </p>
                      )}
                      {d.last_message && <p className="max-w-[36ch] truncate text-body-sm text-on-surface-muted">{d.last_message.preview ?? "Message hidden by a moderator"}</p>}
                    </td>
                    <td className="px-gutter-lg py-gutter-md text-body-sm">
                      {d.counterpart.full_name} <span className="text-on-surface-muted">({d.counterpart.party})</span>
                    </td>
                    <td className="px-gutter-lg py-gutter-md">
                      <div className="flex items-center gap-gutter-sm">
                        <DealStatusBadge status={d.status} />
                        {d.unread_count > 0 && (
                          <span className="rounded-full bg-primary px-2 py-0.5 font-label text-label-sm text-on-primary" aria-label={`${d.unread_count} unread messages`}>
                            {d.unread_count > 99 ? "99+" : d.unread_count}
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-gutter-lg py-gutter-md text-body-sm text-on-surface-muted">{formatWhen(d.updated_at)}</td>
                    <td className="px-gutter-lg py-gutter-md text-right">
                      <div className="flex flex-wrap justify-end gap-2">
                        {d.contract_id && (
                          <Link to={`/deals/${d.id}`} className="inline-flex w-fit items-center gap-1 whitespace-nowrap rounded-md border border-outline-variant px-gutter-sm py-1.5 font-label text-label-sm text-on-surface-muted transition-colors hover:bg-surface-muted">
                            Deal room
                          </Link>
                        )}
                        <Link to={cta.to} className="inline-flex w-fit items-center gap-1 whitespace-nowrap rounded-md border border-primary px-gutter-md py-1.5 font-label text-label-md text-primary transition-colors hover:bg-primary hover:text-on-primary">
                          {cta.label} →
                        </Link>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </section>
      )}
      {list.hasNextPage && (
        <Button variant="secondary" className="mx-auto w-auto" loading={list.isFetchingNextPage} loadingLabel="Loading..." onClick={() => list.fetchNextPage()}>
          Load more
        </Button>
      )}
      {list.isFetchNextPageError && <Alert>More deals did not load. Try again.</Alert>}
    </div>
  );
}
