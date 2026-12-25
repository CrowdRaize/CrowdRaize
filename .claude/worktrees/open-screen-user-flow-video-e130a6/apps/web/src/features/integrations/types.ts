import type { Health } from "@/features/dashboards/types";

export type Provider = "jira" | "notion";
export type IntegrationStatus = "connected" | "error" | "revoked";

export type IntegrationResourceRef = {
  id: string;
  name: string;
  type: string;
};

export type Integration = {
  id: string;
  startup_id: string;
  provider: Provider;
  status: IntegrationStatus;
  account_name: string;
  account_ref: string;
  scopes: string[];
  resources: IntegrationResourceRef[];
  last_synced_at: string | null;
  last_error: string;
  consecutive_failures?: number;
  created_at: string;
  updated_at: string;
};

export type IntegrationResource = IntegrationResourceRef & {
  selected: boolean;
};

export type VelocityPoint = {
  sprint: string;
  points: number;
};

export type JiraBlocker = {
  key: string;
  summary: string;
};

export type JiraRecentIssue = {
  key: string;
  summary: string;
  status: string;
  assignee_name: string | null;
  updated_at: string;
  url: string | null;
};

export type JiraProgress = {
  sprint_name: string | null;
  sprint_start: string | null;
  sprint_end: string | null;
  completion_pct: string | null;
  completion_basis: string | null;
  velocity: VelocityPoint[];
  open_issues: number;
  blockers: JiraBlocker[];
  recent_issues: JiraRecentIssue[];
};

export type NotionMilestoneNote = {
  title: string;
  status: string | null;
  updated_at: string;
};

export type NotionProgress = {
  page_count: number;
  pages_by_status: Record<string, number>;
  milestone_notes: NotionMilestoneNote[];
};

export type StartupProgress = {
  startup_id: string;
  jira: JiraProgress | null;
  notion: NotionProgress | null;
  indicator: Health;
  fetched_at: string | null;
  stale: boolean;
  connections: Record<Provider, string | null>;
};

export type ProgressLiveStatus = {
  ok: boolean;
  expires_in: number;
};
