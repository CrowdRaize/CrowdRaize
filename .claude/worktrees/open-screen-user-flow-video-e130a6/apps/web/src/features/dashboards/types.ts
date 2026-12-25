/** Shapes verified against dashboards/services.py (`build_founder_dashboard`) and dashboards/api/serializers.py. */

/** Money maps are keyed by currency; amounts are integer minor units (cents). CrowdRaise is USD only. */
export type MoneyMap = Record<string, number>;

export type RoundBlock = { round_type: string | null; opens_on: string | null; closes_on: string | null; days_remaining: number | null; is_active: boolean };
export type PitchViews = { views: number; unique_viewers: number; window_days: number };

export type DealStatusKey = "open" | "summary_pending" | "agreed" | "contracting";

export type OfferSummary = {
  id: string;
  investment_amount_minor: number;
  equity_pct: string;
  status: string;
  proposed_by: "founder" | "investor";
};

export type Offer = {
  deal_id: string;
  investor: { id: string; short_name: string };
  status: string;
  updated_at: string | null;
  latest_offer?: OfferSummary | null;
};

export type StartupCard = {
  id: string;
  name: string;
  slug: string;
  tagline: string;
  industry: string;
  stage: string;
  status: string;
  currency: string;
  equity_offered_pct: string | null;
  funding_ask_minor: number | null;
  raised_minor: number;
  held_minor: number;
  released_minor: number;
  funding_progress_pct: string | null;
  committed_minor: number;
  committed_investors: number;
  round: RoundBlock | null;
  pitch_views: PitchViews | null;
  live_demo_url: string | null;
  offers: Offer[];
  offers_total: number;
};

export type MilestoneRef = { id: string; seq: number; title: string; status: string; due_at: string | null; overdue: boolean };
export type Deadline = { kind: "phase" | "milestone"; ref_id: string; seq: number; due_at: string | null; overdue: boolean };

export type ContractCard = {
  id: string;
  startup: { id: string; name: string };
  investor: { id: string; full_name: string };
  status: string;
  on_hold: boolean;
  amount_minor: number;
  currency: string;
  funded_minor: number;
  held_minor: number;
  released_minor: number;
  current_milestone: MilestoneRef | null;
  next_deadline: Deadline | null;
};

export type TimelineMilestone = {
  id: string;
  contract_id: string;
  startup_id: string;
  seq: number;
  title: string;
  due_at: string | null;
  status: string;
  release_amount_minor: number;
  currency: string;
  overdue: boolean;
};

export type FundingPoint = { date: string; currency: string; amount_minor: number };
export type ActivityItem = { kind: string; text: string; at: string; link: string };

export type FounderDashboard = {
  as_of: string;
  metrics: {
    total_raised: MoneyMap;
    held_balance: MoneyMap;
    released: MoneyMap;
    fees_deducted: MoneyMap;
    refunded: MoneyMap;
    committed: MoneyMap;
    active_contracts: number;
    active_investors: number;
    pending_offers: number;
    deals: Record<DealStatusKey, number>;
    pitch_views: PitchViews | null;
  };
  startups: StartupCard[];
  contracts: ContractCard[];
  milestones_timeline: TimelineMilestone[];
  funding_series: FundingPoint[];
  activity: ActivityItem[];
};

/** `GET /dashboards/investor` (`build_investor_dashboard`). Money is minor units; `roi_pct` is a 2-decimal string per currency. */
export type Health = "on_track" | "at_risk" | "off_track" | "unknown";

export type Investment = {
  contract_id: string;
  startup: { id: string; name: string; slug: string; industry: string; stage: string };
  status: string;
  on_hold: boolean;
  currency: string;
  amount_minor: number;
  deployed_minor: number;
  held_minor: number;
  released_minor: number;
  fees_paid_minor: number;
  refunded_minor: number;
  returns_minor: number;
  next_milestone: MilestoneRef | null;
  next_deadline: Deadline | null;
  last_distribution: { distribution_id: string; amount_minor: number; at: string | null } | null;
  indicator: Health;
};

export type InvestorDashboard = {
  as_of: string;
  metrics: {
    deployed: MoneyMap;
    released: MoneyMap;
    held_balance: MoneyMap;
    fees_paid: MoneyMap;
    refunded: MoneyMap;
    total_returns: MoneyMap;
    roi_pct: Record<string, string>;
    committed: MoneyMap;
    startups_count: number;
    active_contracts: number;
    deals: Record<DealStatusKey, number>;
    active_deals: number;
    awaiting_my_review: number;
  };
  portfolio_health: { worst: Health; counts: Record<Health, number> };
  investments: Investment[];
  pending_contracts?: {
    contract_id: string;
    deal_id: string;
    startup: { id: string; name: string };
    status: string;
    currency: string;
    amount_minor: number;
    equity_pct: string;
    updated_at: string;
  }[];
  active_deals?: {
    deal_id: string;
    startup: { id: string; name: string };
    status: string;
    contract_id: string | null;
    updated_at: string;
    latest_offer?: OfferSummary | null;
  }[];
};

/** Admin operations data. There is no aggregate admin-dashboard endpoint, so the page reads three admin lists, each behind its own permission. */
export type AdminPage<T> = { results: T[]; next_cursor: string | null };

export type AuditEntry = {
  seq: number;
  ts: string;
  actor_id: string | null;
  actor_role: string | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  data: Record<string, unknown>;
};
export type AuditVerify = { valid: boolean; checked: number; first_invalid_seq: number | null };

export type VerificationItem = {
  id: string;
  user: { id: string; full_name: string; role: string; country: string | null; state: string | null };
  status: "auto_passed" | "needs_review" | string;
  attempt: number;
  id_document_type: string | null;
  confidence: string | null;
  queued_at: string | null;
  created_at: string;
  business_days_waiting: number | null;
};
