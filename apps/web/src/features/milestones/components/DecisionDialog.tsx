import { useEffect, useRef, useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { dollarsExact } from "@/features/dashboards/format";
import { REASON_MIN } from "../constants";
import { milestoneMessage } from "../errors";
import { useDecide } from "../hooks";
import type { Decision } from "../hooks";
import type { Milestone } from "../types";
import { Amount } from "./Bits";

/** Confirms a decision that moves money. An administrator always gives a reason; the investor only when rejecting. */
export function DecisionDialog({ contractId, milestone: m, decision, asAdmin = false, onClose }: { contractId: string; milestone: Milestone; decision: Decision["decision"]; asAdmin?: boolean; onClose: () => void }) {
  const [reason, setReason] = useState("");
  const decide = useDecide(contractId, m.id, asAdmin);
  const box = useRef<HTMLDivElement>(null);
  const approve = decision === "approve";
  const needsReason = asAdmin || !approve;
  const open = asAdmin ? ["submitted", "escalated"].includes(m.status) : m.status === "submitted";
  const title = `${approve ? "Approve" : "Request changes to"} milestone ${m.seq}`;

  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    box.current?.focus();
    return () => opener?.focus();
  }, []);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape" && !decide.isPending) return onClose();
    if (e.key !== "Tab" || !box.current) return;
    const stops = [...box.current.querySelectorAll<HTMLElement>("textarea, button:not(:disabled)")];
    const edge = e.shiftKey ? stops[0] : stops.at(-1);
    if (document.activeElement === edge || document.activeElement === box.current) {
      e.preventDefault();
      (e.shiftKey ? stops.at(-1) : stops[0])?.focus();
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-deep-navy/40 p-gutter-md"
      onClick={(e) => {
        if (e.target === e.currentTarget && !decide.isPending) onClose();
      }}
    >
      <div ref={box} role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} onKeyDown={onKeyDown} className="max-h-[90vh] w-full max-w-[520px] overflow-y-auto rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-lg focus:outline-none">
        <form
          className="flex flex-col gap-gutter-md"
          onSubmit={(e) => {
            e.preventDefault();
            decide.mutate({ decision, reason: reason.trim() }, { onSuccess: onClose });
          }}
        >
          <div>
            <h2 className="font-title text-title-md">{title}</h2>
            <p className="text-body-sm text-on-surface-muted">{m.title}</p>
          </div>
          {approve ? (
            <>
              <dl className="divide-y divide-outline-variant text-body-md tabular-nums">
                <Amount label="Released from the held balance" value={dollarsExact(m.release_amount_minor - m.released_amount_minor)} />
                <Amount label="Founder's platform fee" value={dollarsExact(m.founder_fee_minor)} />
                <Amount label="The founder receives" value={dollarsExact(m.net_to_founder_minor)} strong />
              </dl>
              <p className="text-body-sm text-on-surface-muted">This starts the release. You cannot undo it here.</p>
            </>
          ) : (
            <p className="text-body-sm text-on-surface-muted">No money is released. The founder reads your reason and can send new evidence.</p>
          )}
          {needsReason && (
            <div className="flex flex-col gap-1">
              <label htmlFor="decision-reason" className="font-label text-label-md">{approve ? "Reason for approving" : asAdmin ? "Reason: what is missing?" : "What is missing?"} ({REASON_MIN} to 1,000 characters)</label>
              <textarea id="decision-reason" rows={4} maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} className="rounded border border-outline-variant bg-surface p-gutter-sm text-body-sm" />
            </div>
          )}
          {decide.isError && <Alert>{milestoneMessage(decide.error)}</Alert>}
          <div className="flex flex-wrap gap-gutter-sm">
            <Button type="submit" className="w-auto" disabled={!open || (needsReason && reason.trim().length < REASON_MIN)} loading={decide.isPending} loadingLabel="Saving...">
              {approve ? "Approve and release" : "Send back"}
            </Button>
            <Button variant="secondary" className="w-auto" disabled={decide.isPending} onClick={onClose}>Cancel</Button>
          </div>
        </form>
      </div>
    </div>
  );
}
