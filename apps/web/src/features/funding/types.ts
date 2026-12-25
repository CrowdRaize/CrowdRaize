/** Funding responses (`apps/core/crowdraise/funding/api`). Money is integer minor units (cents), USD only. */
export type PhaseStatus = "scheduled" | "instructions_sent" | "paid" | "overdue" | "failed" | "cancelled" | "refunded";
export type BlockedReason = "country_required" | "country_not_supported" | "state_required" | "accreditation_required";

export type HeldPayment = { contract_id: string; balance_minor: number; currency: string; status: "open" | "closed"; ready: boolean };

export type Phase = {
  seq: number;
  amount_minor: number;
  investor_fee_minor: number;
  processing_cost_minor: number;
  /** Amount plus the investor fee. */
  total_charged_minor: number;
  /** What the bank debit takes: total charged plus the pass-through processing cost. */
  amount_due_minor: number;
  currency: string;
  due_at: string;
  opens_at: string;
  grace_ends_at: string;
  status: PhaseStatus;
  payment_started_at: string | null;
  paid_at: string | null;
  failure_reason: string | null;
  failure_kind: "failed" | "returned" | null;
  /** Filled for the investor only. */
  blocked_reason: BlockedReason | null;
  refunded_minor: number;
};

export type Instructions = {
  phase_seq: number;
  phase_amount_minor: number;
  platform_fee_minor: number;
  processing_cost_minor: number;
  total_charged_minor: number;
  amount_due_minor: number;
  platform_fee_investor_pct: string;
  currency: string;
  due_at: string;
  checkout_url: string | null;
  expires_at: string | null;
  payment_methods: string[];
  status: PhaseStatus;
};

export type FeeBreakdown = {
  contract_id: string;
  frozen: boolean;
  currency: string;
  platform_fee_investor_pct: string;
  platform_fee_founder_pct: string;
  investor_fees_minor: number;
  founder_fees_minor: number;
  investor_fees_paid_minor: number;
  investor_fees_refunded_minor: number;
  founder_fees_taken_minor: number;
  per_phase: { seq: number; amount_minor: number; fee_minor: number; status: string }[];
  per_milestone: { seq: number; release_amount_minor: number; fee_minor: number; net_to_founder_minor: number }[];
};

export type RefundReason = "termination" | "cooling_off_cancellation" | "failed_funding" | "dispute_decision" | "admin";
export type Refund = {
  id: string;
  phase_seq: number | null;
  amount_minor: number;
  /** Null for the founder. */
  platform_fee_refunded_minor: number | null;
  total_refunded_minor: number | null;
  currency: string;
  reason: RefundReason;
  status: "pending" | "succeeded" | "failed";
  created_at: string;
};

export type Page<T> = { results: T[]; next_cursor: string | null };
