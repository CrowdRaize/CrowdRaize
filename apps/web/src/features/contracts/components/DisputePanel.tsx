import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { formatDate } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { formatUsd } from "@/features/startups/money";
import type { Role } from "@/stores/auth";
import { DISPUTE_STATUS_LABEL, OUTCOME_LABEL } from "../constants";
import { contractMessage } from "../errors";
import { useDisputes, useRaiseDispute, useWithdraw } from "../hooks";
import type { ContractDetail, DisputeOutcome } from "../types";

const TEXTAREA = "rounded border border-outline-variant bg-surface-card p-gutter-sm text-body-sm";

function Reason({ id, label, hint, submit, pending, error, onCancel, withOutcome }: {
  id: string; label: string; hint: string; submit: (reason: string, outcome?: DisputeOutcome) => void; pending: boolean; error: unknown; onCancel: () => void; withOutcome?: boolean;
}) {
  const [reason, setReason] = useState("");
  const [outcome, setOutcome] = useState<DisputeOutcome | "">("");
  return (
    <form
      className="flex flex-col gap-gutter-xs"
      onSubmit={(e) => {
        e.preventDefault();
        submit(reason.trim(), outcome || undefined);
      }}
    >
      {error !== null && error !== undefined && <Alert>{contractMessage(error)}</Alert>}
      <label htmlFor={id} className="font-label text-label-md">{label}</label>
      <textarea id={id} rows={4} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} className={TEXTAREA} />
      <p className="text-label-sm text-on-surface-muted">{hint} {reason.trim().length}/2000</p>
      {withOutcome && (
        <>
          <label htmlFor={`${id}-outcome`} className="font-label text-label-md">What outcome do you want? (optional)</label>
          <select id={`${id}-outcome`} value={outcome} onChange={(e) => setOutcome(e.target.value as DisputeOutcome | "")} className="min-h-[44px] rounded border border-outline-variant bg-surface-card px-gutter-sm text-body-md">
            <option value="">No preference</option>
            {Object.entries(OUTCOME_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </>
      )}
      <div className="flex gap-gutter-sm">
        <Button type="submit" className="w-auto" disabled={reason.trim().length < 20} loading={pending} loadingLabel="Sending...">Submit</Button>
        <Button variant="secondary" className="w-auto" onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}

/** Disputes and the investor's cooling-off cancellation (LEGAL). A dispute freezes the contract until CrowdRaise decides. */
export function DisputePanel({ c, role }: { c: ContractDetail; role: Role }) {
  const list = useDisputes(c.id);
  const raise = useRaiseDispute(c.id);
  const withdraw = useWithdraw(c.id);
  const [mode, setMode] = useState<"raise" | "withdraw" | null>(null);
  const ended = c.status === "COMPLETED" || c.status === "TERMINATED";
  const coolingOff = c.status === "COOLING_OFF";
  const canRaise = !ended && !c.open_dispute && c.status !== "DRAFT" && c.status !== "PENDING_SIGNATURES";
  const canWithdraw = coolingOff && role === "investor" && !c.open_dispute;
  const items = list.data?.results ?? [];

  return (
    <section id="disputes" aria-labelledby="h-disputes" className="flex flex-col gap-gutter-sm border-t border-outline-variant pt-gutter-md">
      <h2 id="h-disputes" className="font-headline text-headline-sm">Disputes</h2>
      {c.open_dispute && <Alert tone="warning" title="A dispute is open">While it is open the contract is frozen and no money moves. CrowdRaise reviews it and both parties are notified of the outcome.</Alert>}

      {list.isPending ? (
        <Loading label="Loading disputes..." />
      ) : list.isError ? (
        <Alert>{contractMessage(list.error)}</Alert>
      ) : items.length === 0 ? (
        <p className="text-body-sm text-on-surface-muted">There are no disputes on this contract.</p>
      ) : (
        <ul className="flex flex-col gap-gutter-sm">
          {items.map((d) => (
            <li key={d.id} className="flex flex-col gap-1 rounded border border-outline-variant bg-surface p-gutter-sm text-body-sm">
              <div className="flex flex-wrap items-center gap-gutter-sm">
                <span className="font-label text-label-lg">{d.kind === "cooling_off_cancellation" ? "Cooling-off cancellation" : d.kind === "fraud_report" ? "Fraud report" : "Dispute"}</span>
                <span className="rounded-full bg-surface-muted px-2 py-0.5 font-label text-label-sm">{DISPUTE_STATUS_LABEL[d.status] ?? d.status}</span>
                <span className="ml-auto text-label-sm text-on-surface-muted">{formatDate(d.created_at)}</span>
              </div>
              <p className="whitespace-pre-wrap break-words">{d.reason}</p>
              {d.frozen_amount_minor > 0 && <p className="text-on-surface-muted tabular-nums">Amount on hold: {formatUsd(d.frozen_amount_minor)}</p>}
              {d.requested_outcome && <p className="text-on-surface-muted">Requested: {OUTCOME_LABEL[d.requested_outcome] ?? d.requested_outcome}</p>}
              {d.response && <p className="text-on-surface-muted">Response: {d.response}</p>}
              {d.status === "resolved" && <p>Outcome: {OUTCOME_LABEL[d.outcome] ?? d.outcome}{d.resolution_reason && `. ${d.resolution_reason}`}</p>}
            </li>
          ))}
        </ul>
      )}

      {mode === "raise" ? (
        <Reason id="dispute-reason" label="What is the problem?" hint="Describe what happened, at least 20 characters." pending={raise.isPending} error={raise.error} onCancel={() => setMode(null)} withOutcome
          submit={(reason, outcome) => raise.mutate({ reason, requested_outcome: outcome }, { onSuccess: () => setMode(null) })} />
      ) : mode === "withdraw" ? (
        <Reason id="withdraw-reason" label="Why are you cancelling?" hint="Cancelling during the cooling-off period refunds your investment. At least 20 characters." pending={withdraw.isPending} error={withdraw.error} onCancel={() => setMode(null)}
          submit={(reason) => withdraw.mutate(reason, { onSuccess: () => setMode(null) })} />
      ) : (
        <div className="flex flex-wrap gap-gutter-sm">
          {canWithdraw && c.countdowns.cooling_off_ends_at && (
            <Button variant="secondary" className="w-auto" onClick={() => setMode("withdraw")}>Cancel during cooling-off</Button>
          )}
          {canRaise && <Button variant="secondary" className="w-auto" onClick={() => setMode("raise")}>Raise a dispute</Button>}
        </div>
      )}
    </section>
  );
}
