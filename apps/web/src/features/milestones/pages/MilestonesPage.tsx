import { useQueries } from "@tanstack/react-query";
import { Flag } from "lucide-react";
import { Link } from "react-router";
import { Button } from "@/components/ui/Button";
import { useContracts } from "@/features/contracts/hooks";
import type { ContractSummary } from "@/features/contracts/types";
import { dollarsExact } from "@/features/dashboards/format";
import { formatDate } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { useAuthStore } from "@/stores/auth";
import { DidNotLoad, EmptyState, MilestoneBadge } from "../components/Bits";
import { PayoutPrompt } from "../components/MilestonesPanel";
import { SUBMITTABLE } from "../constants";
import { milestonesQuery } from "../hooks";
import type { Milestone } from "../types";

const UNSIGNED = ["DRAFT", "PENDING_SIGNATURES"];

/** All milestones of your signed contracts, with what needs you first. */
export function MilestonesPage() {
  const investor = useAuthStore((s) => s.me?.role) === "investor";
  const contracts = useContracts();
  const signed = (contracts.data?.pages.flatMap((p) => p.results) ?? []).filter((c) => !UNSIGNED.includes(c.status));
  const lists = useQueries({ queries: signed.map((c) => milestonesQuery(c.id)) });

  const canAct = (c: ContractSummary, m: Milestone) => c.status === "ACTIVE" && (investor ? m.status === "submitted" : !c.on_hold && SUBMITTABLE.includes(m.status));
  const urgent = (c: ContractSummary, m: Milestone) => canAct(c, m) && (investor || m.is_overdue || m.status === "rejected");
  const cards = signed.map((c, i) => ({ c, q: lists[i]!, rank: Math.max(0, ...(lists[i]!.data ?? []).map((m) => (urgent(c, m) ? 2 : canAct(c, m) ? 1 : 0))) })).sort((a, b) => b.rank - a.rank);
  const count = cards.reduce((n, { c, q }) => n + (q.data ?? []).filter((m) => urgent(c, m)).length, 0);
  const some = `${count} milestone${count === 1 ? "" : "s"}`;
  const loading = lists.some((q) => q.isPending);

  return (
    <div className="flex flex-col gap-gutter-lg">
      <div className="flex flex-wrap items-end justify-between gap-gutter-sm">
        <div>
          <h1 className="font-headline text-headline-md">{investor ? "Milestone reviews" : "Milestones"}</h1>
          <p className="text-body-md text-on-surface-muted">{investor ? "Review the founder's evidence. Approving a milestone releases its money." : "Send evidence when a milestone is done. The investor's approval releases its money."}</p>
        </div>
        {!investor && <Link to="/settings/payouts" className="font-label text-label-md text-primary hover:underline">Payout account →</Link>}
      </div>
      {!investor && <PayoutPrompt />}
      {contracts.isPending ? (
        <Loading label="Loading your contracts..." />
      ) : contracts.isError && !contracts.data ? (
        <DidNotLoad error={contracts.error} onRetry={contracts.refetch} />
      ) : signed.length === 0 && !contracts.hasNextPage ? (
        <EmptyState icon={<Flag className="h-8 w-8 text-on-surface-muted" aria-hidden="true" />} title="No milestones yet">Once a contract is signed, its milestones appear here.</EmptyState>
      ) : (
        <>
          <p role="status" className="text-body-md">
            {loading ? "Loading milestones..." : investor ? (count ? `${some} ${count === 1 ? "needs" : "need"} your review.` : "Nothing is waiting for your review.") : count ? `${some} ${count === 1 ? "is" : "are"} overdue or sent back to you.` : "Nothing is overdue."}
          </p>
          {cards.map(({ c, q }) => (
            <section key={c.id} aria-label={c.startup.name} className="overflow-hidden rounded-md border border-outline-variant bg-surface-card">
              <div className="flex flex-wrap items-center justify-between gap-gutter-sm border-b border-outline-variant px-gutter-lg py-gutter-md">
                <div className="min-w-0"><h2 className="font-title text-title-md">{c.startup.name}</h2><p className="text-body-sm text-on-surface-muted">{c.title}{c.on_hold && " · On hold"}</p></div>
                <Link to={`/contracts/${c.id}`} className="font-label text-label-md text-primary hover:underline">Open contract →</Link>
              </div>
              <div className="px-gutter-lg py-gutter-sm">
                {q.isPending ? (
                  <Loading label="Loading..." />
                ) : q.isError ? (
                  <p role="alert" className="text-body-sm text-error">These milestones did not load. <button type="button" className="underline" onClick={() => void q.refetch()}>Try again</button></p>
                ) : q.data.length === 0 ? (
                  <p className="text-body-sm text-on-surface-muted">No milestones have been created for this contract.</p>
                ) : (
                  <ol className="divide-y divide-outline-variant">
                    {q.data.map((m) => (
                      <li key={m.id} className="flex flex-wrap items-center justify-between gap-gutter-sm py-gutter-sm text-body-sm tabular-nums">
                        <div className="min-w-0">
                          <p className="font-label text-label-lg">{m.seq}. {m.title}</p>
                          <p className="text-on-surface-muted">
                            {dollarsExact(m.release_amount_minor)} · {m.status === "submitted" && m.review_deadline_at ? `Review by ${formatDate(m.review_deadline_at)}` : `Due ${formatDate(m.due_at)}`}
                            {m.is_overdue && <span className="font-label text-error"> · Overdue</span>}
                          </p>
                        </div>
                        <div className="flex items-center gap-gutter-md">
                          <MilestoneBadge status={m.status} />
                          <Link to={`/contracts/${c.id}?tab=milestones`} className="whitespace-nowrap font-label text-label-md text-primary hover:underline">{canAct(c, m) ? (investor ? "Review evidence" : "Submit evidence") : "Details"}<span className="sr-only"> for {m.title}</span> →</Link>
                        </div>
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            </section>
          ))}
          {contracts.hasNextPage && <Button variant="secondary" className="mx-auto w-auto" loading={contracts.isFetchingNextPage} loadingLabel="Loading..." onClick={() => contracts.fetchNextPage()}>Load more contracts</Button>}
        </>
      )}
    </div>
  );
}
