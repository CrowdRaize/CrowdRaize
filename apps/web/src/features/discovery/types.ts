/** `apps/core/crowdraise/matching/api`. Money is integer minor units (USD). */
export type StartupCard = {
  startup_id: string;
  name: string;
  tagline: string;
  industry: string;
  stage: string;
  funding_ask_minor: number | null;
  currency: string;
  equity_offered_pct: string | null;
  /** 0 to 100. */
  score: number;
  match_pct: number;
  has_live_poc: boolean;
  published_at: string | null;
  founder?: {
    id: string;
    display_name: string;
    headline: string;
    links: Record<string, string>;
  };
};

export type FeedMeta = {
  disclaimer: string;
  advisory_scope: string;
  ai_generated: boolean;
  profile_completeness_pct: number;
  profile_complete: boolean;
  scores_refreshing: boolean;
  accreditation_status: string;
};

export type Feed = { results: StartupCard[]; next_cursor: string | null; meta: FeedMeta };

export type MatchingPreferences = {
  industries: string[];
  stages: string[];
  ticket_min_minor: number | null;
  ticket_max_minor: number | null;
  currency: string;
  risk_appetite: string | null;
  profile_completeness_pct: number;
  profile_complete: boolean;
  missing_fields: string[];
};

export type PreferencesInput = Pick<MatchingPreferences, "industries" | "stages" | "ticket_min_minor" | "ticket_max_minor" | "currency" | "risk_appetite">;
