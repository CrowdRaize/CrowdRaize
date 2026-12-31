import { Link, useParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { useMessages } from "@/features/deals/hooks";
import { cn } from "@/lib/cn";
import { LegalPanel } from "@/features/legal/components/LegalPanel";
import { RecordPanel } from "@/features/legal/components/RecordPanel";
import { MilestonesPanel } from "@/features/milestones/components/MilestonesPanel";
import { StatementPanel } from "@/features/milestones/components/StatementPanel";
import { formatDate, formatWhen } from "@/features/platform/format";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { useAuthStore } from "@/stores/auth";
import { DisputePanel } from "../components/DisputePanel";
import { HistoryPanel } from "../components/HistoryPanel";
import { SigningPanel } from "../components/SigningPanel";
import { Stepper } from "../components/Stepper";
import { ContractStatusBadge } from "../components/StatusBadge";
import { TerminationPanel } from "../components/TerminationPanel";
import { TermsSection } from "../components/TermsSection";
import { HOLD_LABEL } from "../constants";
import { useContract } from "../hooks";
import { useContractLive } from "../realtime";

const NAV = [
  ["terms", "1. Agreed terms"],
  ["draft-clauses", "2. Draft & clauses"],
  ["transcript", "3. Deal transcript"],
  ["payments", "4. Payments"],
  ["milestones", "5. Milestones"],
  ["statement", "6. Statement"],
  ["history", "7. Status history"],
  ["disputes", "8. Disputes"],
] as const;

function DealTranscriptSection({ dealId }: { dealId: string }) {
  const q = useMessages(dealId);
  const msgs = q.data?.results ?? [];
  return (
    <section id="transcript" className="flex flex-col gap-gutter-sm border-t border-outline-variant pt-gutter-md">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-title text-title-md">Preserved Negotiation Transcript</h2>
        <Link to={`/deals/${dealId}`} className="font-label text-label-sm text-primary hover:underline">
          View Deal Room →
        </Link>
      </div>
      {q.isPending ? (
        <p className="text-body-sm text-on-surface-muted">Loading deal room messages…</p>
      ) : msgs.length === 0 ? (
        <p className="text-body-sm text-on-surface-muted">No messages were recorded in this deal room.</p>
      ) : (
        <details className="rounded border border-outline-variant bg-surface p-gutter-sm">
          <summary className="cursor-pointer font-label text-label-md text-on-surface">
            Show full conversation history ({msgs.length} message{msgs.length === 1 ? "" : "s"})
          </summary>
          <ul className="mt-2 flex max-h-[320px] flex-col gap-2 overflow-y-auto text-body-sm">
            {msgs.map((m) => (
              <li key={m.seq} className="rounded border border-outline-variant bg-surface-card px-3 py-2">
                <div className="flex items-center justify-between gap-2 font-label text-label-sm text-on-surface-muted">
                  <span className="capitalize">{m.sender_kind}</span>
                  <span>{formatWhen(m.created_at)}</span>
                </div>
                <p className="mt-0.5 whitespace-pre-wrap text-on-surface">{m.hidden ? "Message hidden by moderator" : m.body}</p>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

/** Contract workspace for both parties. */
export function ContractPage() {
  const { id = "" } = useParams();
  const q = useContract(id);
  const live = useContractLive(id);
  const me = useAuthStore((s) => s.me);
  const role = me?.role === "investor" ? "investor" : "founder";

  if (q.isPending) return <Loading label="Opening the contract..." />;
  if (q.isError) return <LoadError error={q.error} onRetry={() => q.refetch()} what="This contract" />;
  const c = q.data;
  const isParty = me?.id === c.founder.id || me?.id === c.investor.id;
  const signed = !["DRAFT", "PENDING_SIGNATURES", "TERMINATED"].includes(c.status);
  const started = !["DRAFT", "PENDING_SIGNATURES"].includes(c.status);
  const coolingEnds = c.countdowns.cooling_off_ends_at;

  return (
    <div className="flex flex-col gap-gutter-lg">
      <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
        <div className="flex flex-wrap items-center gap-gutter-md">
          <Link to="/contracts" className="font-label text-label-md text-primary hover:underline">← Contracts</Link>
          <h1 className="font-title text-title-md">{c.title}</h1>
        </div>
        <div className="flex items-center gap-gutter-sm">
          {started && (
            <Link to={`/contracts/${c.id}/funding`} className="inline-flex w-fit items-center gap-1 whitespace-nowrap rounded-md border border-primary px-gutter-md py-1.5 font-label text-label-md text-primary transition-colors hover:bg-primary hover:text-on-primary">Funding and held balance →</Link>
          )}
          <ContractStatusBadge status={c.status} />
          <span className={cn("font-label text-label-sm", live === "open" ? "text-success" : "text-on-surface-muted")} role="status">
            {live === "open" ? "Live" : live === "closed" ? "Offline" : "Reconnecting..."}
          </span>
        </div>
      </div>

      {c.on_hold && (
        <Alert tone="warning" title="This contract is on hold">
          It was paused by {HOLD_LABEL[c.hold_source ?? ""] ?? "CrowdRaise"}. Payments and changes are paused until the hold is cleared. You will be notified.
        </Alert>
      )}
      {c.status === "TERMINATED" && <Alert tone="info" title="This contract has ended">It was terminated and no further payments will be made.</Alert>}
      {c.status === "COMPLETED" && <Alert tone="success" title="This contract is complete">All obligations are fulfilled.</Alert>}
      {c.status === "COOLING_OFF" && coolingEnds && (
        <Alert tone="info" title="Cooling-off period">
          The investor can cancel for a full refund until {formatDate(coolingEnds)} ({c.cooling_off_days} days).
        </Alert>
      )}

      <Stepper status={c.status} />

      <div className="grid grid-cols-1 items-start gap-gutter-lg lg:grid-cols-12">
        <nav aria-label="Contract sections" className="flex flex-col gap-1 rounded-md border border-outline-variant bg-surface-card p-gutter-md shadow-card lg:col-span-3">
          {NAV.filter(([anchor]) => started || anchor !== "statement").map(([anchor, label]) => (
            <a key={anchor} href={`#${anchor}`} className="rounded px-3 py-2 font-label text-label-md text-on-surface-muted hover:bg-surface-muted">{label}</a>
          ))}
        </nav>
        <article className="flex flex-col gap-gutter-lg rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card lg:col-span-9">
          <p className="rounded border border-outline-variant bg-surface-muted p-3 font-mono text-mono-md text-on-surface-muted">
            Between {c.founder.full_name} (founder) and {c.investor.full_name} (investor)
            · Based on deal summary v{c.summary_version} · Contract draft v{c.version || 1}
          </p>
          {isParty && (
            <>
              <div className="flex flex-wrap gap-gutter-md font-label text-label-md text-primary">
                <Link to={`/contracts/${c.id}/draft`} className="hover:underline">Open the draft on its own page →</Link>
                <Link to={`/contracts/${c.id}/briefing`} className="hover:underline">My private briefing →</Link>
              </div>
              <SigningPanel contract={c} party={role} />
              {signed && <RecordPanel contractId={c.id} />}
              {c.deal_id && <LegalPanel dealId={c.deal_id} otherParty={(role === "founder" ? c.investor : c.founder).full_name} />}
            </>
          )}
          <TermsSection c={c} showMilestones={!started} />
          {started && <MilestonesPanel contract={c} />}
          {started && <StatementPanel contractId={c.id} />}
          {c.deal_id && <DealTranscriptSection dealId={c.deal_id} />}
          <HistoryPanel id={c.id} />
          <TerminationPanel c={c} role={role} />
          <DisputePanel c={c} role={role} />
        </article>
      </div>
    </div>
  );
}
