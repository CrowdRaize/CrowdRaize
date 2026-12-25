import type { Page } from "@/features/platform/types";

export type StartupStatus = "draft" | "pitching" | "ready" | "published" | "funded" | "closed";
export type NextAction = "continue_pitch" | "review_documents" | "view_pitch_page";

/** `GET /startups/{id}` (startups/serializers.py). Owner-only fields are absent for other viewers. */
export type Startup = {
  id: string;
  name: string;
  slug: string;
  tagline: string;
  industry: string;
  stage: string;
  status: StartupStatus;
  /** Integer cents, always USD. */
  funding_ask_minor: number | null;
  currency: "USD";
  /** Decimal string such as "10.00". */
  equity_offered_pct: string | null;
  live_demo_url: string | null;
  moderation_state: string;
  published_at: string | null;
  /** Optimistic-concurrency version: required on PATCH. */
  version: number;
  created_at: string;
  updated_at: string;
  is_owner: boolean;
  progress_pct: number;
  next_action: NextAction;
  issuer?: { legal_entity_name: string | null; entity_state: string | null; ein_masked: string | null; ein_last4_set: boolean } | null;
  form_d?: { due_at: string | null; reference: string | null; filed_at: string | null } | null;
};

export type StartupPage = Page<Startup>;

export type StepKey = "problem" | "solution" | "target_users" | "market" | "revenue_model" | "technology" | "team" | "funding_ask" | "equity_offered";
export type StepStatus = "pending" | "current" | "completed";

export type PitchStep = { key: StepKey; title: string; status: StepStatus; followups: number; forced: boolean; can_force_complete: boolean };
export type PitchAnswer = { text: string; structured: Record<string, unknown> | null; draft?: Record<string, unknown> | null; forced?: boolean };
export type TranscriptEntry = { role: "founder" | "assistant"; content: string; step: StepKey; ts: string; sufficient?: boolean };

export type PitchSession = {
  startup_id: string;
  steps: PitchStep[];
  answers: Partial<Record<StepKey, PitchAnswer>>;
  transcript: TranscriptEntry[];
  progress_pct: number;
  current_step: StepKey | null;
  completed_at: string | null;
  ai_generated: true;
};

export type TurnResult = {
  step: StepKey;
  reply: string;
  step_status: StepStatus;
  sufficient: boolean;
  structured_answer: Record<string, unknown> | null;
  progress_pct: number;
  next_step: StepKey | null;
  followups: number;
  can_force_complete: boolean;
};

export type ArtifactKind = "feasibility" | "deck" | "proposal" | "summary";
export type ArtifactStatus = "queued" | "generating" | "ready" | "failed";
export type Quality = {
  status: "passed" | "flagged" | "unchecked";
  attempts?: number;
  weighted?: number;
  scores?: Record<string, number>;
  weak_sections?: string[];
  code_issues?: string[];
};
export type ArtifactItem = {
  id: string;
  version: number;
  status: ArtifactStatus;
  context_version: number;
  format: string;
  stale: boolean;
  ai_generated: true;
  ai_model: string | null;
  created_at: string;
  job_id?: string | null;
  quality?: Quality | null;
  error?: unknown;
};
export type ArtifactsView = {
  kinds: Record<ArtifactKind, { latest: ArtifactItem | null; history: ArtifactItem[] }>;
  context_version: number;
  generating: boolean;
  all_ready: boolean;
};

export type PublicPitch = {
  startup: Pick<Startup, "id" | "name" | "slug" | "tagline" | "industry" | "stage" | "status" | "funding_ask_minor" | "currency" | "equity_offered_pct" | "published_at" | "live_demo_url"> & {
    owner: { id?: string; display_name: string; headline?: string; links?: Record<string, string> };
  };
  pitch: { steps: Array<{ key: StepKey; title: string; structured: Record<string, unknown> | null; text?: string }> };
  documents: Array<{ id: string; kind: ArtifactKind; version: number; format: string; created_at: string }>;
  ai_analysis: { score: number; verdict: string; highlights: Array<{ type: "strength" | "concern"; text: string }>; advisory_scope: "information_only" } | null;
  poc_url: string | null;
  preview: boolean;
  ai_generated: true;
};
