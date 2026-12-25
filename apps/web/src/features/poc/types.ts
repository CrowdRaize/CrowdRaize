/** `apps/core/crowdraise/poc/api`. A PoC is the interactive demo generated from a startup's pitch. */
export type PocStatus = "generating" | "draft" | "live" | "unpublished" | "taken_down" | "expired";
export type CheckStatus = "pass" | "soft_fail" | "hard_fail";

export type PocSite = {
  poc_id: string;
  status: PocStatus;
  template: string;
  tier: "default" | "upgrade";
  public_url?: string;
  live_version: number | null;
  latest_version: number | null;
  version_count: number;
  expires_at: string | null;
  last_edited_at: string | null;
  published_at: string | null;
  generation_job_id: string | null;
  last_generation_error: { code?: string; message?: string } | null;
  check_summary: { status?: CheckStatus } | null;
  usage: { ai_edits_used?: number; ai_edits_limit?: number; generations_used?: number; generations_limit?: number } | null;
  snapshot_pending: boolean;
  ai_generated: boolean;
  takedown_reason?: string | null;
};

export type VersionSummary = {
  version: number;
  parent_version: number | null;
  edit_source: string;
  ai_generated: boolean;
  created_by_name: string | null;
  created_at: string;
  check_status: CheckStatus | "pending" | null;
  is_live: boolean;
};

export type PocSpec = {
  branding?: { product_name?: string; tagline?: string; tone?: string; font?: string; colors?: Record<"primary" | "secondary" | "background" | "text", string> };
  pages?: { title?: string }[];
} & Record<string, unknown>;

export type VersionDetail = VersionSummary & { ai_model: string; ai_prompt_version: string; spec: PocSpec; patch: unknown; check_report: unknown };

export type PatchOp = { op: "replace" | "add" | "remove" | "move"; path: string; value?: unknown; from?: string };

export type CheckIssue = { code?: string; message?: string; path?: string; severity?: string };
export type CheckResult = { version: number; status: CheckStatus; fix_before_publishing: CheckIssue[]; report: unknown };

export type PreviewLink = { url: string; expires_at: string };

export type ChatPreview = {
  preview_id: string;
  patch: PatchOp[];
  diff: { path?: string; op?: string; before?: unknown; after?: unknown }[];
  summary: string;
  preview_url: string;
  expires_at: string;
  base_version: number;
  check_report: unknown;
};

export type Member = { user_id: string; full_name: string; role: "owner" | "editor"; joined_at: string; email?: string };

export type Page<T> = { results: T[]; next_cursor: string | null };
