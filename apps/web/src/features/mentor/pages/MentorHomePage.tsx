import { Link, Navigate } from "react-router";
import { Button } from "@/components/ui/Button";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { INDUSTRY_LABEL, STAGE_LABEL } from "@/features/startups/constants";
import { useStartups } from "@/features/startups/hooks";

/** `/mentor`: each startup has its own mentor. A founder with one startup goes straight to it. */
export function MentorHomePage() {
  const list = useStartups();
  if (list.isPending) return <Loading label="Loading your startups..." />;
  if (list.isError) return <LoadError error={list.error} onRetry={() => list.refetch()} what="Your startups" />;
  const startups = list.data.pages.flatMap((p) => p.results);
  const only = startups.length === 1 && !list.hasNextPage ? startups[0] : undefined;
  if (only) return <Navigate to={`/mentor/${only.id}`} replace />;

  return (
    <div className="flex max-w-[760px] flex-col gap-gutter-lg">
      <div>
        <h1 className="font-headline text-headline-md">AI mentor</h1>
        <p className="text-body-md text-on-surface-muted">
          {startups.length ? "Each startup has its own mentor, conversation and action items. Choose one to continue." : "Your mentor works from what you tell it about your startup, so create one first."}
        </p>
      </div>
      {startups.length === 0 ? (
        <Link to="/startups/new" className="inline-flex min-h-[44px] items-center self-start rounded bg-primary px-gutter-lg font-label text-label-lg text-on-primary hover:bg-primary-hover">
          Create your first startup
        </Link>
      ) : (
        <ul className="divide-y divide-outline-variant rounded-md border border-outline-variant bg-surface-card shadow-card">
          {startups.map((s) => (
            <li key={s.id}>
              <Link to={`/mentor/${s.id}`} className="block p-gutter-md hover:bg-surface-muted">
                <span className="block break-words font-title text-title-md">{s.name}</span>
                <span className="block text-body-sm text-on-surface-muted">
                  {INDUSTRY_LABEL[s.industry] ?? s.industry} · {STAGE_LABEL[s.stage] ?? s.stage}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {list.hasNextPage && (
        <Button variant="secondary" className="w-auto self-start" loading={list.isFetchingNextPage} loadingLabel="Loading..." onClick={() => list.fetchNextPage()}>
          Load more
        </Button>
      )}
    </div>
  );
}
