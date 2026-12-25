import { ExternalLink, Landmark } from "lucide-react";
import { Link } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { formatDate } from "@/features/platform/format";
import { dollarsExact } from "@/features/dashboards/format";
import { BLOCKED_TEXT, fundingMessage } from "../errors";
import { PAYABLE, PHASE_LABEL, PHASE_TONE } from "../constants";
import { useIssueInstructions } from "../hooks";
import type { Phase } from "../types";
import { cn } from "@/lib/cn";

const Row = ({ label, value, strong }: { label: string; value: string; strong?: boolean }) => (
  <div className={cn("flex justify-between gap-gutter-md py-2", strong && "font-medium")}>
    <dt className={strong ? "" : "text-on-surface-muted"}>{label}</dt>
    <dd>{value}</dd>
  </div>
);

/** The investor's next payment: what will be charged, and the button that starts the ACH bank debit (Stitch v2_15). */
export function PayPanel({ contractId, phase, onHold }: { contractId: string; phase: Phase | undefined; onHold: boolean }) {
  const issue = useIssueInstructions(contractId);
  if (!phase) {
    return (
      <section aria-labelledby="h-pay" className="rounded-md border border-outline-variant bg-surface-card p-gutter-lg">
        <h2 id="h-pay" className="font-headline text-headline-sm">Next payment</h2>
        <p className="mt-1 text-body-md text-on-surface-muted">There is nothing to pay on this contract right now.</p>
      </section>
    );
  }
  const instructions = issue.data;
  const opensAt = new Date(phase.opens_at);
  const notOpen = phase.status === "scheduled" && opensAt.getTime() > Date.now();
  const blocked = phase.blocked_reason;
  const disabled = onHold || !!blocked || notOpen || !PAYABLE.includes(phase.status);
  const label = phase.status === "instructions_sent" ? "Continue to bank debit" : phase.status === "overdue" || phase.status === "failed" ? "Retry bank debit" : "Authorize ACH debit";

  return (
    <section aria-labelledby="h-pay" className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg">
      <div className="flex flex-wrap items-start justify-between gap-gutter-sm">
        <div>
          <span className={cn("rounded-full px-2 py-0.5 font-label text-label-sm", PHASE_TONE[phase.status])}>{PHASE_LABEL[phase.status]}</span>
          <h2 id="h-pay" className="mt-1 font-headline text-headline-sm">Next payment: Phase {phase.seq}</h2>
          <p className="text-body-sm text-on-surface-muted">Due {formatDate(phase.due_at)}</p>
        </div>
      </div>

      <dl className="divide-y divide-outline-variant rounded border border-outline-variant px-gutter-md tabular-nums text-body-md">
        <Row label="Investment amount" value={dollarsExact(phase.amount_minor)} />
        <Row label="Platform fee" value={dollarsExact(phase.investor_fee_minor)} />
        <Row label="ACH processing cost" value={dollarsExact(phase.processing_cost_minor)} />
        <Row label="Total debited from your bank" value={dollarsExact(phase.amount_due_minor)} strong />
      </dl>

      {onHold && <Alert tone="warning">This contract is on hold, so payments are paused.</Alert>}
      {blocked && (
        <Alert tone="warning" title="You cannot fund yet">
          {BLOCKED_TEXT[blocked]} <Link to="/onboarding" className="font-label text-label-lg underline">Open your profile</Link>
        </Alert>
      )}
      {notOpen && !blocked && <Alert tone="info">This payment opens on {formatDate(phase.opens_at)}.</Alert>}
      {phase.failure_reason && <Alert title={phase.failure_kind === "returned" ? "Your bank returned the debit" : "The last debit failed"}>{phase.failure_reason}</Alert>}
      {issue.isError && <Alert>{fundingMessage(issue.error)}</Alert>}

      {instructions?.checkout_url ? (
        <div className="flex flex-col gap-gutter-sm rounded border border-primary/30 bg-primary-container p-gutter-md text-on-primary-container">
          <p className="font-label text-label-lg">Your payment request is ready.</p>
          <p className="text-body-sm">Confirm your bank details on our payment partner&rsquo;s secure page. The payment counts only once your bank confirms it, which can take a few business days.{instructions.expires_at && ` This link expires ${formatDate(instructions.expires_at)}.`}</p>
          <a href={instructions.checkout_url} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-[44px] w-fit items-center gap-2 rounded bg-primary px-gutter-lg font-label text-label-lg text-on-primary hover:bg-primary-hover">
            Continue to your bank <ExternalLink className="h-4 w-4" aria-hidden="true" />
          </a>
        </div>
      ) : (
        <Button className="w-auto self-start" disabled={disabled} loading={issue.isPending} loadingLabel="Preparing..." onClick={() => issue.mutate(phase.seq)}>
          <Landmark className="mr-2 h-[18px] w-[18px]" aria-hidden="true" />
          {label} of {dollarsExact(phase.amount_due_minor)}
        </Button>
      )}
      <p className="text-body-sm text-on-surface-muted">Investments are paid by ACH bank debit in US dollars, into the contract&rsquo;s held-payment account.</p>
    </section>
  );
}
