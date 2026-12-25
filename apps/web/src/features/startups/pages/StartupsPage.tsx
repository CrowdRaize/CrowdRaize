import { ArrowRight, Plus, Rocket } from "lucide-react";
import { Link } from "react-router";
import { Button } from "@/components/ui/Button";
import { INDUSTRY_LABEL, STAGE_LABEL } from "../constants";
import { StatusBadge } from "../components/StatusBadge";
import { LoadError, Loading } from "../components/LoadState";
import { useStartups } from "../hooks";
import type { NextAction, Startup } from "../types";

const ACTION: Record<NextAction, { label: string; to: (id: string) => string }> = {
  continue_pitch: { label: "Continue pitch", to: (id) => `/startups/${id}/pitch` },
  review_documents: { label: "Review documents", to: (id) => `/startups/${id}/documents` },
  view_pitch_page: { label: "View pitch page", to: (id) => `/startups/${id}/view` },
};

function StartupCard({ s }: { s: Startup }) {
  const action = ACTION[s.next_action];
  return (
    <li className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
      <div className="flex items-start justify-between gap-gutter-sm">
        <div className="min-w-0">
          <Link to={`/startups/${s.id}`} className="block truncate font-headline text-headline-sm text-on-surface hover:underline">
            {s.name}
          </Link>
          <p className="truncate text-body-sm text-on-surface-muted">{s.tagline || "No tagline yet"}</p>
        </div>
        <StatusBadge status={s.status} />
      </div>
      <p className="text-body-sm text-on-surface-muted">
        {INDUSTRY_LABEL[s.industry] ?? s.industry} · {STAGE_LABEL[s.stage] ?? s.stage}
      </p>
      <div>
        <div className="mb-1 flex justify-between text-body-sm tabular-nums">
          <span className="text-on-surface-muted">Pitch progress</span>
          <span>{s.progress_pct}%</span>
        </div>
        <div className="h-2 overflow-hidden rounded-full bg-surface-muted" role="progressbar" aria-valuenow={s.progress_pct} aria-valuemin={0} aria-valuemax={100} aria-label={`${s.name} pitch progress`}>
          <div className="h-full bg-electric-blue" style={{ width: `${s.progress_pct}%` }} />
        </div>
      </div>
      <Link to={action.to(s.id)} className="inline-flex items-center gap-1.5 font-label text-label-lg text-primary hover:underline">
        {action.label} <ArrowRight className="h-4 w-4" aria-hidden="true" />
      </Link>
    </li>
  );
}

export function StartupsPage() {
  const list = useStartups();
  const items = list.data?.pages.flatMap((p) => p.results) ?? [];
  return (
    <div className="flex flex-col gap-gutter-lg">
      <div className="flex flex-wrap items-center justify-between gap-gutter-md">
        <div>
          <h1 className="font-headline text-headline-md">Your startups</h1>
          <p className="text-body-md text-on-surface-muted">Build a pitch with AI, generate your documents and publish to investors.</p>
        </div>
        <Link to="/startups/new" className="inline-flex min-h-10 items-center gap-1.5 rounded bg-primary px-gutter-md font-label text-label-md text-on-primary hover:bg-primary-hover">
          <Plus className="h-[18px] w-[18px]" aria-hidden="true" /> New startup / pitch
        </Link>
      </div>
      {list.isPending ? (
        <Loading label="Loading your startups..." />
      ) : list.isError ? (
        <LoadError error={list.error} onRetry={() => list.refetch()} what="Your startups" />
      ) : items.length === 0 ? (
        <section className="flex flex-col items-center gap-gutter-sm rounded-md border border-outline-variant bg-surface-card p-section text-center shadow-card">
          <Rocket className="h-8 w-8 text-on-surface-muted" aria-hidden="true" />
          <h2 className="font-headline text-headline-sm">No startups yet</h2>
          <p className="max-w-[44ch] text-body-md text-on-surface-muted">Create your first startup to start the AI pitch builder.</p>
          <Link to="/startups/new" className="mt-2 inline-flex min-h-[44px] items-center rounded bg-primary px-gutter-lg font-label text-label-lg text-on-primary hover:bg-primary-hover">
            Create your first startup
          </Link>
        </section>
      ) : (
        <>
          <ul className="grid grid-cols-1 gap-gutter-md md:grid-cols-2 xl:grid-cols-3">
            {items.map((s) => (
              <StartupCard key={s.id} s={s} />
            ))}
          </ul>
          {list.hasNextPage && (
            <Button variant="secondary" className="mx-auto w-auto" loading={list.isFetchingNextPage} loadingLabel="Loading..." onClick={() => list.fetchNextPage()}>
              Load more
            </Button>
          )}
        </>
      )}
    </div>
  );
}
