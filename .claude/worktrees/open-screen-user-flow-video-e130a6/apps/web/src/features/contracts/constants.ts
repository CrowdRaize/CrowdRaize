import type { ContractStatus } from "./types";

export const STATUS_LABEL: Record<ContractStatus, string> = {
  DRAFT: "Draft",
  PENDING_SIGNATURES: "Waiting for signatures",
  AWAITING_FUNDING: "Awaiting funding",
  PARTIALLY_FUNDED: "Partially funded",
  COOLING_OFF: "Cooling-off",
  ACTIVE: "Active",
  DISPUTED: "Disputed",
  COMPLETED: "Completed",
  TERMINATED: "Terminated",
};

export const STATUS_TONE: Record<ContractStatus, string> = {
  DRAFT: "bg-surface-muted text-on-surface-muted",
  PENDING_SIGNATURES: "bg-warning-container text-on-warning-container",
  AWAITING_FUNDING: "bg-primary-container text-on-primary-container",
  PARTIALLY_FUNDED: "bg-primary-container text-on-primary-container",
  COOLING_OFF: "bg-tertiary-container text-on-tertiary-container",
  ACTIVE: "bg-success-container text-on-success-container",
  DISPUTED: "bg-error-container text-on-error-container",
  COMPLETED: "bg-success-container text-on-success-container",
  TERMINATED: "bg-surface-muted text-on-surface-muted",
};

/** The six steps of the Stitch contract workspace (v2_14) and the states that sit inside each. */
export const STEPS: { label: string; states: ContractStatus[] }[] = [
  { label: "Draft", states: ["DRAFT"] },
  { label: "Signing", states: ["PENDING_SIGNATURES"] },
  { label: "Funding", states: ["AWAITING_FUNDING", "PARTIALLY_FUNDED"] },
  { label: "Cooling-off", states: ["COOLING_OFF"] },
  { label: "Active", states: ["ACTIVE", "DISPUTED"] },
  { label: "Complete", states: ["COMPLETED"] },
];

export const HOLD_LABEL: Record<string, string> = {
  ai_review: "an automated review",
  admin: "a CrowdRaise administrator",
  suspension: "an account suspension",
  payout_challenge: "a payout challenge",
};

export const OUTCOME_LABEL: Record<string, string> = {
  full_release: "Release the full amount",
  partial_release: "Release part of the amount",
  refund: "Refund",
  extension: "Extend the deadline",
  continue: "Continue the contract",
  terminate: "Terminate the contract",
};

export const DISPUTE_STATUS_LABEL: Record<string, string> = {
  open: "Open",
  awaiting_response: "Waiting for a response",
  under_review: "Under review",
  awaiting_second_approval: "Under review",
  applying: "Applying the decision",
  resolved: "Resolved",
  rejected_out_of_window: "Rejected: outside the window",
};

/** What the viewer should do next, in the words of the hub's "Next action" column. */
export function nextAction(status: ContractStatus, role: "founder" | "investor", onHold: boolean): string {
  if (onHold) return "Review the hold";
  switch (status) {
    case "DRAFT":
      return "Review the contract";
    case "PENDING_SIGNATURES":
      return "Sign the contract";
    case "AWAITING_FUNDING":
    case "PARTIALLY_FUNDED":
      return role === "investor" ? "Fund the contract" : "Waiting for the investor";
    case "COOLING_OFF":
      return "Open workspace";
    case "DISPUTED":
      return "Follow the dispute";
    default:
      return "Open workspace";
  }
}
