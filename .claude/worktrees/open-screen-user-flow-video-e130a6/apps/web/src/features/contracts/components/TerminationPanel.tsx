import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { formatDate } from "@/features/platform/format";
import type { Role } from "@/stores/auth";
import { contractMessage } from "../errors";
import { useAgreeTermination, useRequestTermination } from "../hooks";
import type { ContractDetail } from "../types";

/** Ending an active contract by agreement: one party asks, the other agrees (CNTR-F06). Nothing here ends it alone. */
export function TerminationPanel({ c, role }: { c: ContractDetail; role: Role }) {
  const request = useRequestTermination(c.id);
  const agree = useAgreeTermination(c.id);
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const pending = c.pending_termination;
  const canAsk = c.status === "ACTIVE" && !pending && !c.on_hold;
  if (!pending && !canAsk) return null;
  const error = [request, agree].find((m) => m.isError)?.error;

  return (
    <section id="termination" aria-labelledby="h-termination" className="flex flex-col gap-gutter-sm border-t border-outline-variant pt-gutter-md">
      <h2 id="h-termination" className="font-headline text-headline-sm">Ending the contract by agreement</h2>
      {error !== undefined && <Alert>{contractMessage(error)}</Alert>}
      {pending ? (
        <div className="flex flex-col gap-gutter-sm rounded border border-warning/30 bg-warning-container p-gutter-md text-on-warning-container">
          <p className="font-label text-label-lg">
            {pending.requested_by_role === role ? "You asked to end this contract." : `The ${pending.requested_by_role} asked to end this contract.`}
          </p>
          <p className="text-body-sm">Reason: {pending.reason}</p>
          <p className="text-body-sm">Waiting for {pending.requested_by_role === role ? `the ${role === "founder" ? "investor" : "founder"}` : "you"} to agree. The request expires on {formatDate(pending.expires_at)}.</p>
          {pending.requested_by_role !== role && (
            <Button className="w-auto" loading={agree.isPending} loadingLabel="Agreeing..." onClick={() => agree.mutate(pending.id)}>
              Agree to end the contract
            </Button>
          )}
        </div>
      ) : open ? (
        <form
          className="flex flex-col gap-gutter-xs"
          onSubmit={(e) => {
            e.preventDefault();
            request.mutate(reason.trim(), { onSuccess: () => { setOpen(false); setReason(""); } });
          }}
        >
          <label htmlFor="termination-reason" className="font-label text-label-md">
            Why do you want to end it? The other party will see this. (10 to 2000 characters)
          </label>
          <textarea id="termination-reason" rows={3} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} className="rounded border border-outline-variant bg-surface-card p-gutter-sm text-body-sm" />
          <div className="flex gap-gutter-sm">
            <Button type="submit" className="w-auto" disabled={reason.trim().length < 10} loading={request.isPending} loadingLabel="Sending...">
              Send termination request
            </Button>
            <Button variant="secondary" className="w-auto" onClick={() => setOpen(false)}>
              Cancel
            </Button>
          </div>
        </form>
      ) : (
        <div className="flex flex-col gap-gutter-xs">
          <p className="text-body-sm text-on-surface-muted">Both of you must agree before an active contract can end. If you disagree about something specific, raise a dispute instead.</p>
          <Button variant="secondary" className="w-auto" onClick={() => setOpen(true)}>
            Request termination
          </Button>
        </div>
      )}
    </section>
  );
}
