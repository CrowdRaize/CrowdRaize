import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import type { ContractDetail } from "@/features/contracts/types";
import { dollarsExact } from "@/features/dashboards/format";
import { formatDate } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { useAuthStore } from "@/stores/auth";
import { SUBMITTABLE, releaseText } from "../constants";
import { useMilestones, usePayoutAccount } from "../hooks";
import type { Decision } from "../hooks";
import type { Milestone } from "../types";
import { Amount, DidNotLoad, MilestoneBadge, PayoutHold } from "./Bits";
import { DecisionDialog } from "./DecisionDialog";
import { Evidence } from "./Evidence";
import { EvidenceForm } from "./EvidenceForm";

type Party = "founder" | "investor" | null;

/** Why this party cannot act on milestones now. The same rules as the server's. */
function blockedText(c: ContractDetail, party: Party): string | null {
  if (!party || c.status === "COMPLETED" || c.status === "TERMINATED") return null;
  if (c.status === "DISPUTED" || c.open_dispute?.subject_type === "contract") return "This contract has an open dispute, so its milestones are paused.";
  if (c.status !== "ACTIVE") return "Work on milestones starts once the contract is funded and active.";
  if (c.on_hold) return party === "founder" ? "This contract is on hold, so evidence cannot be sent now." : "This contract is on hold. You can still review evidence, but money moves only after the hold is cleared.";
  return null;
}

function Item({ c, m, party }: { c: ContractDetail; m: Milestone; party: Party }) {
  const [sending, setSending] = useState(false);
  const [deciding, setDeciding] = useState<Decision["decision"] | null>(null);
  const live = c.status === "ACTIVE" && c.open_dispute?.subject_type !== "contract";
  const canSubmit = party === "founder" && live && !c.on_hold && SUBMITTABLE.includes(m.status);
  const canDecide = party === "investor" && live && m.status === "submitted";
  const open = m.net_to_founder_minor > 0 || !m.release;
  const pct = (c.terms_snapshot.fees as { founder_pct?: string } | undefined)?.founder_pct;
  return (
    <li className="flex flex-col gap-gutter-sm rounded border border-outline-variant bg-surface p-gutter-md">
      <div className="flex flex-wrap items-center justify-between gap-gutter-xs">
        <h3 className="font-label text-label-lg">{m.seq}. {m.title}</h3>
        <MilestoneBadge status={m.status} />
      </div>
      {m.description && <p className="text-body-sm text-on-surface-muted">{m.description}</p>}
      <p className="text-body-sm text-on-surface-muted">
        Due {formatDate(m.due_at)}{m.is_overdue && <span className="font-label text-error"> · Overdue</span>}
        {m.status === "submitted" && m.review_deadline_at && ` · Review by ${formatDate(m.review_deadline_at)}`}
      </p>
      <dl className="max-w-[420px] divide-y divide-outline-variant text-body-sm tabular-nums">
        <Amount label="Release amount" value={dollarsExact(m.release_amount_minor)} />
        {m.released_amount_minor > 0 && m.released_amount_minor < m.release_amount_minor && <Amount label="Released so far" value={dollarsExact(m.released_amount_minor)} />}
        <Amount label={`Founder's platform fee${pct ? ` (${pct}%)` : ""}`} value={dollarsExact(open ? m.founder_fee_minor : m.release!.fee_minor)} />
        <Amount label={m.status === "released" ? "Net to the founder" : "The founder receives"} value={dollarsExact(open ? m.net_to_founder_minor : m.release!.net_minor)} strong />
      </dl>
      {m.release ? <p role="status" className="text-body-sm">{releaseText(m.release)}</p> : m.status === "approved" && <p role="status" className="text-body-sm">The release is being prepared.</p>}
      {m.status === "escalated" && <p className="text-body-sm">The review time ran out, so a CrowdRaise administrator will approve or reject this milestone.</p>}
      {m.decision_reason && (
        <p className="rounded bg-surface-muted p-gutter-sm text-body-sm"><span className="font-label">{m.status === "rejected" ? "What to change: " : "Note: "}</span>{m.decision_reason}</p>
      )}
      <Evidence milestone={m} />
      {canSubmit && (sending ? <EvidenceForm contractId={c.id} milestone={m} onClose={() => setSending(false)} /> : <Button className="w-auto self-start" onClick={() => setSending(true)}>{m.evidence ? "Submit new evidence" : "Submit evidence"}</Button>)}
      {canDecide && (
        <div className="flex flex-wrap gap-gutter-sm">
          <Button className="w-auto" onClick={() => setDeciding("approve")}>Approve</Button>
          <Button variant="secondary" className="w-auto" onClick={() => setDeciding("reject")}>Request changes</Button>
        </div>
      )}
      {deciding && <DecisionDialog contractId={c.id} milestone={m} decision={deciding} onClose={() => setDeciding(null)} />}
    </li>
  );
}

/** Founders only: nothing can be paid out without an active payout account. */
export function PayoutPrompt() {
  const { data, isSuccess } = usePayoutAccount();
  if (!isSuccess || data?.status === "active") return null;
  return (
    <Alert tone="warning" title="Your payout account is not ready">
      Approved milestones wait until it is.{" "}
      <Link to="/settings/payouts" className="font-label text-label-lg underline">{data ? "Finish payout setup" : "Set up payouts"}</Link>
    </Alert>
  );
}

/** The contract's milestones: progress, evidence and decisions. Notifications link here with `?tab=milestones`. */
export function MilestonesPanel({ contract: c }: { contract: ContractDetail }) {
  const me = useAuthStore((s) => s.me?.id);
  const party: Party = me === c.founder.id ? "founder" : me === c.investor.id ? "investor" : null;
  const q = useMilestones(c.id);
  const [params] = useSearchParams();
  const box = useRef<HTMLElement>(null);
  const jump = params.get("tab") === "milestones" && q.isSuccess;
  useEffect(() => {
    if (jump) box.current?.scrollIntoView({ block: "start" });
  }, [jump]);

  const rows = q.data ?? [];
  const hold = rows.find((m) => m.payout_hold_until)?.payout_hold_until;
  const blocked = blockedText(c, party);
  const done = rows.filter((m) => m.status === "released").length;
  return (
    <section ref={box} id="milestones" aria-label="Milestones" className="flex scroll-mt-gutter-lg flex-col gap-gutter-md border-t border-outline-variant pt-gutter-md">
      <div className="flex flex-wrap items-baseline justify-between gap-gutter-sm">
        <h2 className="font-title text-title-md">Milestones</h2>
        {rows.length > 0 && <p className="text-body-sm text-on-surface-muted">{done} of {rows.length} released</p>}
      </div>
      {hold && <PayoutHold until={hold} />}
      {party === "founder" && <PayoutPrompt />}
      {blocked && rows.length > 0 && <Alert tone="info">{blocked}</Alert>}
      {q.isPending ? (
        <Loading label="Loading milestones..." />
      ) : q.isError ? (
        <DidNotLoad error={q.error} onRetry={q.refetch} />
      ) : rows.length === 0 ? (
        <p className="text-body-md text-on-surface-muted">No milestones have been created for this contract.</p>
      ) : (
        <ol className="flex flex-col gap-gutter-md">{rows.map((m) => <Item key={m.id} c={c} m={m} party={party} />)}</ol>
      )}
    </section>
  );
}
