import type { PhaseStatus, RefundReason } from "./types";

export const PHASE_LABEL: Record<PhaseStatus, string> = {
  scheduled: "Scheduled",
  instructions_sent: "Ready to pay",
  paid: "Paid",
  overdue: "Overdue",
  failed: "Failed",
  cancelled: "Cancelled",
  refunded: "Refunded",
};
export const PHASE_TONE: Record<PhaseStatus, string> = {
  scheduled: "bg-surface-muted text-on-surface-muted",
  instructions_sent: "bg-primary-container text-on-primary-container",
  paid: "bg-success-container text-on-success-container",
  overdue: "bg-error-container text-on-error-container",
  failed: "bg-error-container text-on-error-container",
  cancelled: "bg-surface-muted text-on-surface-muted",
  refunded: "bg-warning-container text-on-warning-container",
};
/** A phase the investor can still pay (the server's `ISSUABLE`). */
export const PAYABLE: PhaseStatus[] = ["scheduled", "instructions_sent", "overdue", "failed"];

export const REFUND_REASON: Record<RefundReason, string> = {
  termination: "Contract ended",
  cooling_off_cancellation: "Cancelled in the cooling-off period",
  failed_funding: "Funding did not complete",
  dispute_decision: "Dispute decision",
  admin: "Issued by CrowdRaise",
};
