/** Shapes verified against contracts/api/serializers.py, contracts/constants.py, disputes/api/views.py. */

export type ContractStatus = "DRAFT" | "PENDING_SIGNATURES" | "AWAITING_FUNDING" | "PARTIALLY_FUNDED" | "COOLING_OFF" | "ACTIVE" | "DISPUTED" | "COMPLETED" | "TERMINATED";

export type ContractSummary = {
  id: string;
  deal_id: string;
  title: string;
  status: ContractStatus;
  status_version: number;
  on_hold: boolean;
  hold_source: "ai_review" | "admin" | "suspension" | "payout_challenge" | null;
  funding_mode: "lump_sum" | "phased";
  currency: string;
  amount_minor: number | null;
  startup: { id: string; name: string };
  counterpart: { id: string; full_name: string; role: "founder" | "investor" } | null;
  countdowns: { cooling_off_ends_at: string | null };
  created_at: string;
  updated_at: string;
};

export type PendingTermination = {
  id: string;
  requested_by: string;
  requested_by_role: "founder" | "investor";
  reason: string;
  created_at: string;
  expires_at: string;
};

export type OpenDispute = { id: string; kind: string; subject_type: string; status: string };

export type ContractClause = {
  id: string;
  title: string;
  category: string;
  body: string;
};

export type DraftApprovalDetail = {
  party: "founder" | "investor";
  approved_by_name: string;
  approved_at: string;
};

export type ContractDraftVersion = {
  version: number;
  content: string;
  clauses: ContractClause[];
  draft_source: "ai_generated" | "template_approved" | "structured_draft" | "manual_edit";
  ai_generated: boolean;
  legal_review_status:
    | "unreviewed_ai_draft"
    | "party_edited_draft"
    | "legally_reviewed_draft"
    | "mutually_approved"
    | "legally_reviewed_final";
  is_legally_reviewed: boolean;
  is_mutually_approved: boolean;
  change_summary: string;
  created_by: { id: string; full_name: string } | null;
  created_at: string;
  superseded_at: string | null;
  finalized_at: string | null;
  transcript_message_count: number;
  pdf_sha256: string;
  scan_status: string;
  approvals: ("founder" | "investor")[];
  approval_details: DraftApprovalDetail[];
  /** False while the AI review of this version is still to finish. Sending for signature waits for it. */
  checks_complete?: boolean;
  /** `mismatches` block approval. `unmatched` are figures a clause states that are not in the deal. */
  numeric_check?: { passed: boolean; checked_count: number; mismatches: { term_key: string; reason: string }[]; unmatched: { clause_id: string; value: string }[] } | null;
  /** The legal disclaimer of the draft. */
  disclaimer?: string;
  /** Counts only: the server never sends the text of an issue to a party. */
  review_report?: { passed: boolean; rounds: { round: number; issue_count: number; high_count: number }[] } | null;
};

export type DraftResponse = { status: "none" } | ({ status: "ready" } & ContractDraftVersion);
export type Signature = { party: "founder" | "investor"; status: string; signed_at: string | null };

export type ContractDetail = ContractSummary & {
  founder: { id: string; full_name: string };
  investor: { id: string; full_name: string };
  summary_version: number;
  version: number;
  clauses?: ContractClause[];
  /** The confirmed deal terms keyed by term key, plus `fees: {investor_pct, founder_pct}`. Money is in minor units. */
  terms_snapshot: Record<string, unknown>;
  template_key: string;
  template_version: number | null;
  term_end_date: string | null;
  cooling_off_days: number;
  cooling_off_started_at: string | null;
  esign_envelope_id: string;
  countdowns: { cooling_off_ends_at: string | null; cooling_off_started_at: string | null; cooling_off_days: number };
  pending_termination: PendingTermination | null;
  open_dispute: OpenDispute | null;
};

export type Page<T> = { results: T[]; next_cursor: string | null };

export type Transition = {
  id: string;
  from_status: ContractStatus | null;
  to_status: ContractStatus;
  event: string;
  label: string;
  actor_kind: "user" | "system" | "admin" | "webhook";
  actor_id: string | null;
  reason: string;
  status_version: number;
  created_at: string;
  source?: string | null;
};

export type DisputeOutcome = "full_release" | "partial_release" | "refund" | "extension" | "continue" | "terminate";

export type Dispute = {
  id: string;
  subject_type: string;
  subject_id: string;
  contract_id: string | null;
  kind: "standard" | "cooling_off_cancellation" | "fraud_report";
  status: "open" | "awaiting_response" | "under_review" | "awaiting_second_approval" | "applying" | "resolved" | "rejected_out_of_window";
  raised_by_id: string;
  other_party_id: string;
  requested_outcome: DisputeOutcome | null;
  reason: string;
  evidence: string[];
  response: string;
  response_due_at: string | null;
  decision_due_at: string | null;
  frozen_amount_minor: number;
  currency: string;
  outcome: string;
  outcome_amounts: Record<string, unknown>;
  resolution_reason: string;
  resolved_at: string | null;
  created_at: string;
};

/** Message on `contract:{id}`: small and free of private data; `status_version` orders them. */
export type ContractStateEvent = { contract_id: string; status: ContractStatus; status_version: number; on_hold: boolean };
