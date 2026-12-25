import {
  Activity,
  AlertOctagon,
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clock,
  ExternalLink,
  FileText,
  HelpCircle,
  RefreshCw,
  Settings,
} from "lucide-react";
import { Link, useParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { cn } from "@/lib/cn";
import { shortDate } from "@/features/dashboards/format";
import type { Health } from "@/features/dashboards/types";
import { formatWhen } from "@/features/platform/format";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { useAuthStore } from "@/stores/auth";
import { useStartupProgress, useStartupProgressLive } from "../hooks";

const HEALTH_META: Record<
  Health,
  { label: string; description: string; tone: string; Icon: typeof CheckCircle2 }
> = {
  on_track: {
    label: "On track",
    description: "Sprint completion is keeping pace with elapsed sprint time.",
    tone: "bg-success-container text-on-success-container",
    Icon: CheckCircle2,
  },
  at_risk: {
    label: "At risk",
    description: "Sprint completion is trailing elapsed sprint time or velocity dipped.",
    tone: "bg-warning-container text-on-warning-container",
    Icon: AlertTriangle,
  },
  off_track: {
    label: "Off track",
    description: "Sprint completion is significantly behind schedule.",
    tone: "bg-error-container text-on-error-container",
    Icon: AlertOctagon,
  },
  unknown: {
    label: "No progress data",
    description: "Not enough recent Jira sprint data to compute a health signal.",
    tone: "bg-surface-muted text-on-surface-muted",
    Icon: HelpCircle,
  },
};

function elapsedPct(startIso: string | null, endIso: string | null): number | null {
  if (!startIso || !endIso) return null;
  const start = new Date(startIso).getTime();
  const end = new Date(endIso).getTime();
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return null;
  const pct = ((Date.now() - start) / (end - start)) * 100;
  return Math.max(0, Math.min(100, Math.round(pct)));
}

export function StartupProgressPage() {
  const { id = "" } = useParams();
  const role = useAuthStore((s) => s.me?.role);
  const isFounder = role === "founder";

  const progressQ = useStartupProgress(id);
  const live = useStartupProgressLive(id, Boolean(id));

  if (progressQ.isPending) return <Loading label="Loading startup progress..." />;
  if (progressQ.isError) {
    return (
      <LoadError
        error={progressQ.error}
        onRetry={() => void progressQ.refetch()}
        what="Startup progress"
      />
    );
  }

  const data = progressQ.data;
  const health = HEALTH_META[data.indicator] ?? HEALTH_META.unknown;
  const HealthIcon = health.Icon;
  const jira = data.jira;
  const notion = data.notion;
  const hasAnyData = Boolean(jira || notion);

  const completionNum = jira?.completion_pct != null ? Number(jira.completion_pct) : null;
  const expectedPct = jira ? elapsedPct(jira.sprint_start, jira.sprint_end) : null;
  const maxVelocity = jira && jira.velocity.length > 0 ? Math.max(1, ...jira.velocity.map((v) => v.points)) : 1;

  return (
    <div className="mx-auto flex w-full max-w-[1080px] flex-col gap-gutter-lg">
      <header className="flex flex-wrap items-start justify-between gap-gutter-md">
        <div>
          <Link to="/app" className="inline-flex items-center gap-1 font-label text-label-md text-primary hover:underline">
            <ArrowLeft className="h-4 w-4" aria-hidden="true" />
            <span>Back to dashboard</span>
          </Link>
          <h1 className="mt-1 font-headline text-headline-md text-on-surface">Workspace progress</h1>
          <p className="mt-0.5 flex flex-wrap items-center gap-2 text-body-sm text-on-surface-muted tabular-nums">
            <span>
              {data.fetched_at ? `Last updated ${formatWhen(data.fetched_at)}` : "No snapshots synced yet"}
            </span>
            <span aria-hidden="true">·</span>
            <span
              className={cn(
                "inline-flex items-center gap-1 font-label text-label-sm",
                live === "open" ? "text-[#006A61]" : "text-on-surface-muted",
              )}
              role="status"
            >
              <Activity className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{live === "open" ? "Live" : live === "closed" ? "Offline" : "Reconnecting..."}</span>
            </span>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-gutter-sm">
          <button
            type="button"
            onClick={() => void progressQ.refetch()}
            disabled={progressQ.isFetching}
            className="inline-flex min-h-[40px] items-center gap-1.5 rounded border border-outline-variant bg-surface-card px-gutter-md font-label text-label-md text-on-surface transition-colors hover:bg-surface-muted disabled:opacity-60"
          >
            <RefreshCw
              className={cn("h-4 w-4", progressQ.isFetching && "animate-spin motion-reduce:animate-none")}
              aria-hidden="true"
            />
            <span>{progressQ.isFetching ? "Refreshing..." : "Refresh"}</span>
          </button>
          {isFounder && (
            <Link
              to={`/startups/${id}/integrations`}
              className="inline-flex min-h-[40px] items-center gap-1.5 rounded bg-primary px-gutter-md font-label text-label-md text-on-primary transition-colors hover:bg-primary-hover"
            >
              <Settings className="h-4 w-4" aria-hidden="true" />
              <span>Configure Jira / Notion</span>
            </Link>
          )}
        </div>
      </header>

      {data.stale && hasAnyData && (
        <Alert tone="warning" title="Progress data may be stale">
          The latest snapshot is over 30 minutes old or a workspace connection is no longer active.
        </Alert>
      )}

      {!hasAnyData ? (
        <section className="flex flex-col items-start gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-xl shadow-card">
          <span className={cn("inline-flex items-center gap-1.5 rounded-full px-3 py-1 font-label text-label-sm", health.tone)}>
            <HealthIcon className="h-4 w-4" aria-hidden="true" />
            <span>{health.label}</span>
          </span>
          <div>
            <h2 className="font-headline text-headline-sm text-on-surface">No workspace progress synced yet</h2>
            <p className="mt-1 max-w-xl text-body-md text-on-surface-muted">
              {isFounder
                ? "Connect Jira or Notion, choose which projects or pages to track, and run a sync to share verified progress with your investors."
                : "The founder has not connected or synced Jira or Notion for this startup yet."}
            </p>
          </div>
          {isFounder && (
            <Link
              to={`/startups/${id}/integrations`}
              className="inline-flex min-h-[44px] items-center gap-2 rounded bg-primary px-gutter-lg font-label text-label-lg text-on-primary transition-colors hover:bg-primary-hover"
            >
              <Settings className="h-4 w-4" aria-hidden="true" />
              <span>Connect Jira or Notion</span>
            </Link>
          )}
        </section>
      ) : (
        <div className="flex flex-col gap-gutter-lg tabular-nums">
          <section
            aria-label="Health summary"
            className="flex flex-wrap items-center justify-between gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card"
          >
            <div className="flex flex-wrap items-center gap-gutter-md">
              <span
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-full px-3 py-1 font-label text-label-md",
                  health.tone,
                )}
              >
                <HealthIcon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{health.label}</span>
              </span>
              <p className="text-body-sm text-on-surface-muted">{health.description}</p>
            </div>
            <div className="flex items-center gap-gutter-md font-label text-label-sm text-on-surface-muted">
              <span>Jira: {data.connections.jira ?? "not connected"}</span>
              <span>Notion: {data.connections.notion ?? "not connected"}</span>
            </div>
          </section>

          {jira && (
            <>
              <div className="grid grid-cols-1 gap-gutter-lg lg:grid-cols-12">
                <section
                  aria-labelledby="jira-sprint-heading"
                  className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card lg:col-span-7"
                >
                  <div className="flex flex-wrap items-start justify-between gap-gutter-sm">
                    <div>
                      <p className="font-label text-label-sm uppercase text-on-surface-muted">Active Jira sprint</p>
                      <h2 id="jira-sprint-heading" className="mt-0.5 font-headline text-headline-sm text-on-surface">
                        {jira.sprint_name ?? "No active sprint"}
                      </h2>
                      {(jira.sprint_start || jira.sprint_end) && (
                        <p className="mt-0.5 flex items-center gap-1.5 text-body-sm text-on-surface-muted">
                          <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                          <span>
                            {shortDate(jira.sprint_start)} — {shortDate(jira.sprint_end)}
                          </span>
                        </p>
                      )}
                    </div>
                    <div className="text-right">
                      <span className="font-headline text-headline-md text-on-surface">
                        {completionNum !== null ? `${completionNum.toFixed(1)}%` : "—"}
                      </span>
                      <p className="text-body-sm text-on-surface-muted">
                        {jira.completion_basis ? `by ${jira.completion_basis}` : "completion"}
                      </p>
                    </div>
                  </div>

                  <div className="flex flex-col gap-2">
                    <div
                      className="relative h-3 w-full overflow-hidden rounded-sm bg-surface-muted"
                      role="img"
                      aria-label={`Sprint completion ${completionNum ?? 0}%${expectedPct !== null ? `, ${expectedPct}% of sprint elapsed` : ""}`}
                    >
                      <div
                        className="h-full rounded-sm bg-[#19A89A] transition-all"
                        style={{ width: `${Math.max(0, Math.min(100, completionNum ?? 0))}%` }}
                      />
                      {expectedPct !== null && (
                        <div
                          className="absolute inset-y-0 w-0.5 bg-deep-navy"
                          style={{ left: `${expectedPct}%` }}
                          title={`${expectedPct}% of sprint elapsed`}
                        />
                      )}
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-2 text-body-sm text-on-surface-muted">
                      <span>{jira.open_issues} open {jira.open_issues === 1 ? "issue" : "issues"}</span>
                      {expectedPct !== null && <span>{expectedPct}% of sprint time elapsed</span>}
                    </div>
                  </div>
                </section>

                <section
                  aria-labelledby="jira-velocity-heading"
                  className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card lg:col-span-5"
                >
                  <div>
                    <p className="font-label text-label-sm uppercase text-on-surface-muted">Sprint history</p>
                    <h2 id="jira-velocity-heading" className="mt-0.5 font-headline text-headline-sm text-on-surface">
                      Velocity
                    </h2>
                  </div>
                  {jira.velocity.length === 0 ? (
                    <p className="text-body-sm text-on-surface-muted">No closed sprint velocity data yet.</p>
                  ) : (
                    <div className="flex flex-col gap-2.5">
                      {jira.velocity.map((v, idx) => {
                        const pct = Math.max(4, Math.round((v.points / maxVelocity) * 100));
                        const isLatest = idx === jira.velocity.length - 1;
                        return (
                          <div key={v.sprint} className="grid grid-cols-[minmax(0,1fr)_minmax(0,2fr)_auto] items-center gap-3 text-body-sm">
                            <span className="truncate font-medium text-on-surface">{v.sprint}</span>
                            <div className="h-2.5 w-full overflow-hidden rounded-sm bg-surface-muted">
                              <div
                                className={cn("h-full rounded-sm", isLatest ? "bg-primary" : "bg-sky-blue")}
                                style={{ width: `${pct}%` }}
                              />
                            </div>
                            <span className="font-mono text-label-md text-on-surface-muted">{v.points} pts</span>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </section>
              </div>

              <div className="grid grid-cols-1 gap-gutter-lg lg:grid-cols-12">
                <section
                  aria-labelledby="jira-blockers-heading"
                  className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card lg:col-span-5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <h2 id="jira-blockers-heading" className="font-headline text-headline-sm text-on-surface">
                      Blockers
                    </h2>
                    <span
                      className={cn(
                        "rounded-full px-2.5 py-0.5 font-label text-label-sm",
                        jira.blockers.length > 0
                          ? "bg-error-container text-on-error-container"
                          : "bg-surface-muted text-on-surface-muted",
                      )}
                    >
                      {jira.blockers.length}
                    </span>
                  </div>
                  {jira.blockers.length === 0 ? (
                    <p className="text-body-sm text-on-surface-muted">No open blockers reported in Jira.</p>
                  ) : (
                    <ul className="divide-y divide-outline-variant">
                      {jira.blockers.map((b) => (
                        <li key={b.key} className="flex items-start gap-2.5 py-2.5 first:pt-0 last:pb-0 text-body-sm">
                          <span className="shrink-0 rounded bg-error-container px-1.5 py-0.5 font-mono text-label-sm text-on-error-container">
                            {b.key}
                          </span>
                          <span className="text-on-surface">{b.summary}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>

                <section
                  aria-labelledby="jira-issues-heading"
                  className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card lg:col-span-7"
                >
                  <h2 id="jira-issues-heading" className="font-headline text-headline-sm text-on-surface">
                    Recent issues
                  </h2>
                  {jira.recent_issues.length === 0 ? (
                    <p className="text-body-sm text-on-surface-muted">No recent Jira issues synced.</p>
                  ) : (
                    <ul className="divide-y divide-outline-variant">
                      {jira.recent_issues.map((issue) => (
                        <li
                          key={issue.key}
                          className="flex flex-wrap items-center justify-between gap-gutter-sm py-2.5 first:pt-0 last:pb-0 text-body-sm"
                        >
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2">
                              <span className="shrink-0 font-mono text-label-md text-primary">{issue.key}</span>
                              {issue.url ? (
                                <a
                                  href={issue.url}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="inline-flex items-center gap-1 truncate font-medium text-on-surface hover:text-primary hover:underline"
                                >
                                  <span className="truncate">{issue.summary}</span>
                                  <ExternalLink className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                                </a>
                              ) : (
                                <span className="truncate font-medium text-on-surface">{issue.summary}</span>
                              )}
                            </div>
                            <p className="mt-0.5 text-body-sm text-on-surface-muted">
                              {issue.assignee_name ?? "Unassigned"} · Updated {formatWhen(issue.updated_at)}
                            </p>
                          </div>
                          <span className="shrink-0 rounded-full bg-surface-muted px-2.5 py-0.5 font-label text-label-sm text-on-surface">
                            {issue.status}
                          </span>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
              </div>
            </>
          )}

          {notion && (
            <div className="grid grid-cols-1 gap-gutter-lg lg:grid-cols-12">
              <section
                aria-labelledby="notion-pages-heading"
                className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card lg:col-span-5"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <p className="font-label text-label-sm uppercase text-on-surface-muted">Notion workspace</p>
                    <h2 id="notion-pages-heading" className="mt-0.5 font-headline text-headline-sm text-on-surface">
                      Pages by status
                    </h2>
                  </div>
                  <span className="inline-flex items-center gap-1.5 rounded bg-primary-container px-2.5 py-1 font-label text-label-md text-on-primary-container">
                    <FileText className="h-4 w-4" aria-hidden="true" />
                    <span>{notion.page_count} {notion.page_count === 1 ? "page" : "pages"}</span>
                  </span>
                </div>

                {Object.keys(notion.pages_by_status).length === 0 ? (
                  <p className="text-body-sm text-on-surface-muted">No Notion pages synced yet.</p>
                ) : (
                  <ul className="divide-y divide-outline-variant">
                    {Object.entries(notion.pages_by_status).map(([statusName, count]) => (
                      <li key={statusName} className="flex items-center justify-between py-2 first:pt-0 last:pb-0 text-body-sm">
                        <span className="font-medium text-on-surface">{statusName}</span>
                        <span className="font-mono text-label-md text-on-surface-muted">{count}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section
                aria-labelledby="notion-notes-heading"
                className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card lg:col-span-7"
              >
                <h2 id="notion-notes-heading" className="font-headline text-headline-sm text-on-surface">
                  Milestone notes
                </h2>
                {notion.milestone_notes.length === 0 ? (
                  <p className="text-body-sm text-on-surface-muted">No milestone notes tagged in Notion yet.</p>
                ) : (
                  <ul className="divide-y divide-outline-variant">
                    {notion.milestone_notes.map((note, idx) => (
                      <li
                        key={`${note.title}-${idx}`}
                        className="flex flex-wrap items-center justify-between gap-gutter-sm py-2.5 first:pt-0 last:pb-0 text-body-sm"
                      >
                        <div className="min-w-0">
                          <p className="font-medium text-on-surface">{note.title}</p>
                          <p className="text-body-sm text-on-surface-muted">Updated {formatWhen(note.updated_at)}</p>
                        </div>
                        {note.status && (
                          <span className="shrink-0 rounded-full bg-surface-muted px-2.5 py-0.5 font-label text-label-sm text-on-surface">
                            {note.status}
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
