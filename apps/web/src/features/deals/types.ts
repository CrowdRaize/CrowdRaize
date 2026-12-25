/** Shapes verified against apps/core/crowdraise/deals/serializers.py, messages.py, term_service.py, agent, summary.py. */

export type DealStatus = "open" | "summary_pending" | "agreed" | "contracting" | "contracted" | "abandoned";
export type Party = "founder" | "investor";

export type OfferStatus = "pending" | "accepted" | "rejected" | "countered" | "superseded";

export type DealOffer = {
  id: string;
  deal_id: string;
  version: number;
  proposed_by: Party;
  investment_amount_minor: number;
  currency: string;
  auto_calculated_equity_pct: string | null;
  equity_pct: string;
  is_custom_equity: boolean;
  note: string;
  status: OfferStatus;
  responded_by: Party | null;
  responded_at: string | null;
  rejection_reason: string;
  created_at: string;
};

export type DealOfferList = {
  offers: DealOffer[];
  startup_terms: {
    funding_ask_minor: number | null;
    equity_offered_pct: string | null;
    currency: string;
  };
  deal_status: DealStatus;
  locked: boolean;
};

export type FinalizeDealResponse = {
  deal_id: string;
  deal_status: DealStatus;
  contract_id: string | null;
  summary: Summary | null;
  mutually_confirmed: boolean;
  founder_confirmed: boolean;
  investor_confirmed: boolean;
};

export type Deal = {
  id: string;
  status: DealStatus;
  version: number;
  my_party: Party;
  startup: {
    id: string;
    name: string;
    industry: string;
    stage: string;
    funding_ask_minor?: number | null;
    equity_offered_pct?: string | null;
    currency?: string;
  };
  counterpart: { id: string; full_name: string; party: Party };
  last_message: { seq: number; sender_kind: SenderKind; preview: string | null; created_at: string } | null;
  unread_count: number;
  latest_offer?: DealOffer | null;
  contract_id: string | null;
  created_at: string;
  updated_at: string;
};

export type DealDetail = Deal & {
  founder: { id: string; full_name: string };
  investor: { id: string; full_name: string };
  abandoned_by: Party | null;
  abandoned_reason: string | null;
  abandoned_at: string | null;
  last_message_seq: number;
  my_last_read_seq: number;
  /** False until a summary has been drafted; the summary endpoint would answer 404. */
  has_summary?: boolean;
};

export type DealPage = { results: Deal[]; next_cursor: string | null };

export type SenderKind = "founder" | "investor" | "orchestrator" | "system";

export type Message = {
  id: string;
  deal_id: string;
  seq: number;
  sender_kind: SenderKind;
  sender_id: string | null;
  /** `null` while a moderator has hidden the message. */
  body: string | null;
  client_id: string | null;
  meta: Record<string, unknown>;
  hidden: boolean;
  created_at: string;
  hidden_reason?: string;
};

export type History = { results: Message[]; latest_seq: number; has_more_before: boolean };

export type TermState = "pending" | "under_discussion" | "confirmed";

export type Term = {
  key: string;
  label: string;
  value: unknown;
  state: TermState;
  version: number;
  proposed_by: Party;
  founder_agreed: boolean;
  investor_agreed: boolean;
  discussion_count: number;
  updated_at: string;
};

export type TermList = { terms: Term[]; deal_status: DealStatus; locked: boolean };
export type AllowedTerms = { mode: string; instrument: string | null; allowed_term_keys: string[]; source: string };

export type Position = { term_key: string; limit_value: string; direction: "min" | "max"; updated_at: string };
export type Positions = { positions: Position[]; numeric_term_keys: string[] };

export type AgentOutputKind = "analysis" | "flag" | "suggestion" | "deadlock_note";
export type AgentOutput = {
  id: string;
  run_id: string | null;
  kind: AgentOutputKind;
  /** analysis `{text}`; suggestion `{text, rationale}`; flag `{id, term_key, severity, reason, source}`; deadlock_note `{text, term_key, result}`. */
  content: Record<string, unknown>;
  status: "shown" | "used" | "dismissed";
  ai_generated: boolean;
  ai_model: string | null;
  ai_prompt_version: string | null;
  advisory_scope: string;
  created_at: string;
  used_at: string | null;
};
export type AgentPage = { results: AgentOutput[]; next_cursor: string | null };

export type TermSheetItem = {
  key: string;
  label: string;
  required: boolean;
  state: string;
  value: unknown;
  value_display: string;
  version: number | null;
  founder_agreed: boolean;
  investor_agreed: boolean;
  rows?: Record<string, unknown>[];
};
export type TermSheet = {
  deal_id: string;
  generated_at: string;
  currency: string;
  sections: { title: string; items: TermSheetItem[] }[];
  completeness_pct: number;
  open_required_keys: string[];
};

export type Finding = {
  id: string;
  source: string;
  severity: "high" | "medium" | "low";
  message: string;
  term_keys: string[];
  blocking: boolean;
  ai_generated: boolean;
};

export type Fees = {
  currency: string;
  investor_fee_pct: string;
  founder_fee_pct: string;
  payments: { seq: number; due_date: string | null; amount_minor: number; investor_fee_minor: number; total_minor: number }[];
  releases: { seq: number; title: string; due_date: string; release_amount_minor: number; founder_fee_minor: number; net_minor: number }[];
  totals: { investor_fee_minor: number; investor_total_payable_minor: number; founder_fee_minor: number; founder_net_total_minor: number };
};

export type Summary = {
  id: string;
  deal_id: string;
  version: number;
  status: "draft" | "confirmed" | "superseded";
  terms: Record<string, unknown>;
  term_sources: Record<string, string>;
  unconfirmed_terms: Record<string, unknown>[];
  conflicts: { term_key: string; confirmed_value: unknown; extracted_value: unknown }[];
  fees: Fees | null;
  fee_rates: Record<string, string>;
  founder_confirmed: boolean;
  investor_confirmed: boolean;
  my_confirmed: boolean;
  review_status: "not_run" | "pending" | "complete" | "llm_unavailable";
  review_findings: Finding[];
  ai_generated: boolean;
  ai_filled_keys: string[];
  created_by_party: Party;
  superseded_reason: string | null;
  created_at: string;
  ai_fill?: string;
};

/** One server event on a room channel: `{channel, type, data, ts}`. */
export type RoomEvent = { channel: string; type: string; data: Record<string, unknown>; ts: string };
