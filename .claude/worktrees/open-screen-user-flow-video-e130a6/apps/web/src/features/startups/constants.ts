import type { ArtifactKind, StartupStatus, StepKey } from "./types";

// The values below are the backend's own (onboarding/constants.py, startups/models.py, startups/pitch_steps.py).
export const INDUSTRIES = ["fintech", "healthtech", "edtech", "agritech", "ecommerce", "logistics", "saas", "ai_ml", "cleantech", "media", "gaming", "proptech", "other"] as const;
export const STAGES = ["idea", "mvp", "early_revenue", "growth"] as const;

export const INDUSTRY_LABEL: Record<string, string> = { fintech: "Fintech", healthtech: "Healthtech", edtech: "Edtech", agritech: "Agritech", ecommerce: "E-commerce", logistics: "Logistics", saas: "SaaS", ai_ml: "AI / ML", cleantech: "Cleantech", media: "Media", gaming: "Gaming", proptech: "Proptech", other: "Other" };
export const STAGE_LABEL: Record<string, string> = { idea: "Idea", mvp: "MVP", early_revenue: "Early revenue", growth: "Growth" };

export const STATUS_LABEL: Record<StartupStatus, string> = { draft: "Draft", pitching: "Pitching", ready: "Ready to publish", published: "Published", funded: "Funded", closed: "Closed" };
export const STATUS_TONE: Record<StartupStatus, string> = {
  draft: "bg-surface-muted text-on-surface-muted",
  pitching: "bg-primary-container text-on-primary-container",
  ready: "bg-tertiary-container text-on-tertiary-container",
  published: "bg-success-container text-on-success-container",
  funded: "bg-success-container text-on-success-container",
  closed: "bg-surface-muted text-on-surface-muted",
};

export const STEP_ORDER: StepKey[] = ["problem", "solution", "target_users", "market", "revenue_model", "technology", "team", "funding_ask", "equity_offered"];
export const STRUCTURED_ONLY: StepKey[] = ["funding_ask", "equity_offered"];

export const KIND_ORDER: ArtifactKind[] = ["feasibility", "deck", "proposal", "summary"];
export const KIND_LABEL: Record<ArtifactKind, { title: string; note: string }> = {
  feasibility: { title: "Feasibility report", note: "PDF, generated first" },
  deck: { title: "Pitch deck", note: "PowerPoint (PPTX)" },
  proposal: { title: "Proposal", note: "PDF" },
  summary: { title: "Executive summary", note: "PDF" },
};

/** 50 states and DC (the backend also accepts territories). */
export const US_STATES = "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split(" ");

/** Why publishing is blocked, per `details.missing[]` of `409 not_ready_to_publish`. */
export const MISSING_LABEL: Record<string, string> = {
  status_ready: "Finish the pitch so the startup reaches Ready.",
  artifacts_ready: "Generate all four documents for the latest pitch.",
  owner_active: "Your account must be active.",
  issuer_missing: "Add the legal entity, state and EIN in the optional section above.",
  flagged_unreviewed: "A document was flagged for review. Review it, then confirm below.",
};
