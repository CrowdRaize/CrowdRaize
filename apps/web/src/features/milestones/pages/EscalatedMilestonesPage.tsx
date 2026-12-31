import { ClipboardCheck } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { dollarsExact } from "@/features/dashboards/format";
import { formatDate } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { useAuthStore } from "@/stores/auth";
import { Amount, DidNotLoad, EmptyState, PayoutHold } from "../components/Bits";
import { DecisionDialog } from "../components/DecisionDialog";
import { Evidence } from "../components/Evidence";
import { useEscalated } from "../hooks";
import type { Decision } from "../hooks";
import type { EscalatedMilestone } from "../types";

function Card({ m }: { m: EscalatedMilestone }) {
  const [deciding, setDeciding] = useState<Decision["decision"] | null>(null);
  return (
    <li className="flex flex-col gap-gutter-sm rounded-md border border-outline-variant bg-surface-card p-gutter-lg">
      <div className="flex flex-wrap items-start justify-between gap-gutter-sm">
        <div><p className="text-body-sm text-on-surface-muted">{m.startup_name}</p><h2 className="font-title text-title-md">{m.seq}. {m.title}</h2></div>
        <Link to={`/contracts/${m.contract_id}?tab=milestones`} className="font-label text-label-md text-primary hover:underline">Open contract →</Link>
      </div>
      {m.description && <p className="text-body-sm text-on-surface-muted">{m.description}</p>}
      {m.review_deadline_at && <p className="text-body-sm">The investor had until {formatDate(m.review_deadline_at)} to review this.</p>}
      {m.payout_hold_until && <PayoutHold until={m.payout_hold_until} />}
      <Evidence milestone={m} />
      <dl className="max-w-[420px] divide-y divide-outline-variant text-body-sm tabular-nums">
        <Amount label="To release" value={dollarsExact(m.release_amount_minor - m.released_amount_minor)} />
        <Amount label="Founder's platform fee" value={dollarsExact(m.founder_fee_minor)} />
        <Amount label="The founder receives" value={dollarsExact(m.net_to_founder_minor)} strong />
      </dl>
      <div className="flex flex-wrap gap-gutter-sm">
        <Button className="w-auto" onClick={() => setDeciding("approve")}>Approve</Button>
        <Button variant="secondary" className="w-auto" onClick={() => setDeciding("reject")}>Reject</Button>
      </div>
      {deciding && <DecisionDialog asAdmin contractId={m.contract_id} milestone={m} decision={deciding} onClose={() => setDeciding(null)} />}
    </li>
  );
}

/** Milestones the investor did not review in time, longest waiting first. */
export function EscalatedMilestonesPage() {
  const admin = useAuthStore((s) => s.me?.admin);
  const allowed = Boolean(admin && (admin.is_super_admin || admin.permissions.includes("contracts")));
  const q = useEscalated(allowed);
  const rows = q.data?.pages.flatMap((p) => p.results) ?? [];
  if (!allowed) return <Alert title="Contracts permission required">Your admin account does not include the contracts permission needed to decide milestones.</Alert>;
  return (
    <div className="flex flex-col gap-gutter-lg">
      <div>
        <h1 className="font-headline text-headline-md">Escalated milestones</h1>
        <p className="text-body-md text-on-surface-muted">The investor did not review these in time. Approving releases the money; rejecting sends the milestone back to the founder.</p>
      </div>
      {q.isPending ? (
        <Loading label="Loading milestones..." />
      ) : q.isError && !q.data ? (
        <DidNotLoad error={q.error} onRetry={q.refetch} />
      ) : rows.length === 0 ? (
        <EmptyState icon={<ClipboardCheck className="h-8 w-8 text-on-surface-muted" aria-hidden="true" />} title="Nothing is waiting">Milestones appear here when an investor misses the review deadline.</EmptyState>
      ) : (
        <ul className="flex flex-col gap-gutter-md">{rows.map((m) => <Card key={m.id} m={m} />)}</ul>
      )}
      {q.hasNextPage && <Button variant="secondary" className="mx-auto w-auto" loading={q.isFetchingNextPage} loadingLabel="Loading..." onClick={() => q.fetchNextPage()}>Load more</Button>}
    </div>
  );
}
