import { Compass, SlidersHorizontal, Video } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import { INDUSTRY_LABEL, STAGE_LABEL } from "@/features/startups/constants";
import { SelectField } from "@/features/startups/components/StartupFields";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { formatUsd } from "@/features/startups/money";
import { PreferencesPanel } from "../components/PreferencesPanel";
import { useFeed } from "../hooks";
import type { StartupCard } from "../types";

const INDUSTRY_OPTIONS = Object.entries(INDUSTRY_LABEL) as Array<[string, string]>;
const STAGE_OPTIONS = Object.entries(STAGE_LABEL) as Array<[string, string]>;

function Card({ s }: { s: StartupCard }) {
  return (
    <article className="flex flex-col justify-between gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg">
      <div className="flex flex-col gap-gutter-sm">
        <div className="flex items-start justify-between gap-gutter-sm">
          <h2 className="font-headline text-headline-sm">{s.name}</h2>
          <span className="shrink-0 rounded-full bg-primary-container px-2.5 py-1 font-label text-label-sm text-on-primary-container" aria-label={`${s.match_pct} percent match`}>{s.match_pct}% match</span>
        </div>
        <div className="flex flex-wrap gap-1.5 font-label text-label-sm">
          <span className="rounded-full bg-surface-muted px-2 py-0.5">{STAGE_LABEL[s.stage] ?? s.stage}</span>
          <span className="rounded-full bg-surface-muted px-2 py-0.5">{INDUSTRY_LABEL[s.industry] ?? s.industry}</span>
          {s.has_live_poc && <span className="inline-flex items-center gap-1 rounded-full bg-primary-container px-2 py-0.5 text-on-primary-container"><Video className="h-3 w-3" aria-hidden="true" />Live demo</span>}
        </div>
        <p className="text-body-md text-on-surface-muted">{s.tagline || "No tagline yet."}</p>
        {s.founder && (
          <p className="text-body-sm text-on-surface-muted">
            Founder:{" "}
            <Link to={`/founders/${s.founder.id}`} className="font-label text-label-md text-primary hover:underline">
              {s.founder.display_name}
            </Link>
            {s.founder.headline ? ` · ${s.founder.headline}` : ""}
          </p>
        )}
      </div>
      <div className="flex flex-col gap-gutter-sm border-t border-outline-variant pt-gutter-md">
        <dl className="flex justify-between text-body-sm tabular-nums">
          <div><dt className="text-on-surface-muted">Raising</dt><dd className="font-medium">{formatUsd(s.funding_ask_minor)}</dd></div>
          <div className="text-right"><dt className="text-on-surface-muted">Equity offered</dt><dd className="font-medium">{s.equity_offered_pct ? `${s.equity_offered_pct}%` : "Not set"}</dd></div>
        </dl>
        <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
          <Link to={`/pitch/${s.startup_id}`} className="inline-flex w-fit items-center gap-1 whitespace-nowrap rounded-md border border-primary px-gutter-md py-1.5 font-label text-label-md text-primary transition-colors hover:bg-primary hover:text-on-primary">View startup and pitch →</Link>
          {s.founder && (
            <Link to={`/founders/${s.founder.id}`} className="font-label text-label-md text-primary hover:underline">
              Founder profile
            </Link>
          )}
        </div>
      </div>
    </article>
  );
}

/** Stitch v2_09: startup discovery, ranked by how well each published startup fits the investor's preferences. */
export function DiscoverPage() {
  const [hideEngaged, setHideEngaged] = useState(true);
  const [editing, setEditing] = useState(false);
  const [params, setParams] = useSearchParams();
  const text = params.get("q") ?? "";
  const [stage, setStage] = useState("");
  const [industry, setIndustry] = useState("");
  const feed = useFeed(hideEngaged);
  const pages = feed.data?.pages ?? [];
  const meta = pages[0]?.meta;
  const all = pages.flatMap((p) => p.results);
  const needle = text.trim().toLowerCase();
  const items = all.filter(
    (s) => (!stage || s.stage === stage) && (!industry || s.industry === industry) && (!needle || `${s.name} ${s.tagline} ${INDUSTRY_LABEL[s.industry] ?? ""} ${STAGE_LABEL[s.stage] ?? ""}`.toLowerCase().includes(needle)),
  );
  const filtered = !!(needle || stage || industry);

  return (
    <div className="flex flex-col gap-gutter-lg">
      <section aria-label="Filters" className="rounded-md border border-outline-variant bg-surface-card p-gutter-md">
        <div className="grid grid-cols-1 items-end gap-gutter-md md:grid-cols-12">
          <div className="md:col-span-3"><SelectField label="Stage" options={STAGE_OPTIONS} placeholder="All stages" value={stage} onChange={(e) => setStage(e.target.value)} /></div>
          <div className="md:col-span-3"><SelectField label="Industry" options={INDUSTRY_OPTIONS} placeholder="All industries" value={industry} onChange={(e) => setIndustry(e.target.value)} /></div>
          <label className="flex min-h-11 items-center gap-2 text-body-sm md:col-span-4">
            <input type="checkbox" checked={hideEngaged} onChange={(e) => setHideEngaged(e.target.checked)} className="h-4 w-4 accent-primary" />
            Hide startups I am already talking to
          </label>
          <div className="flex justify-end md:col-span-2">
            <Button variant="secondary" className="w-auto shrink-0" onClick={() => setEditing((v) => !v)} aria-expanded={editing} aria-label="Preferences" title="Preferences">
              <span className="inline-flex items-center gap-2 whitespace-nowrap">
                <SlidersHorizontal className="h-[18px] w-[18px]" aria-hidden="true" />Preferences
              </span>
            </Button>
          </div>
        </div>
      </section>

      {editing && <PreferencesPanel onDone={() => setEditing(false)} />}

      {meta?.scores_refreshing && <Alert tone="info" title="Updating your matches">We are re-scoring startups against your preferences. This page refreshes on its own.</Alert>}
      {meta && !meta.profile_complete && (
        <Alert tone="info" title={`Your profile is ${meta.profile_completeness_pct}% complete`}>
          A fuller profile gives better matches. <button type="button" className="font-label text-label-lg underline" onClick={() => setEditing(true)}>Update your preferences</button>
        </Alert>
      )}

      {feed.isPending ? (
        <Loading label="Finding startups for you..." />
      ) : feed.isError ? (
        <LoadError error={feed.error} onRetry={() => feed.refetch()} what="Startups" />
      ) : items.length === 0 ? (
        <section className={cn("flex flex-col items-center gap-gutter-sm rounded-md border border-outline-variant bg-surface-card p-section text-center")}>
          <Compass className="h-8 w-8 text-on-surface-muted" aria-hidden="true" />
          <h2 className="font-headline text-headline-sm">{filtered ? "No startups match your filters" : "No startups to show yet"}</h2>
          <p className="max-w-[48ch] text-body-md text-on-surface-muted">
            {filtered ? "Clear a filter to see more." : hideEngaged ? "Nothing new matches your preferences right now. Widen your preferences, or show the startups you are already talking to." : "No startups are published yet. Check back soon."}
          </p>
          {filtered && <Button variant="secondary" className="w-auto" onClick={() => { setParams({}, { replace: true }); setStage(""); setIndustry(""); }}>Clear filters</Button>}
        </section>
      ) : (
        <>
          <p className="text-body-sm text-on-surface-muted" role="status">{items.length} startup{items.length === 1 ? "" : "s"}{filtered ? " match your filters" : ""}</p>
          <div className="grid grid-cols-1 gap-gutter-lg md:grid-cols-2 xl:grid-cols-3">{items.map((s) => <Card key={s.startup_id} s={s} />)}</div>
        </>
      )}
      {feed.hasNextPage && (
        <Button variant="secondary" className="mx-auto w-auto" loading={feed.isFetchingNextPage} loadingLabel="Loading..." onClick={() => feed.fetchNextPage()}>Load more</Button>
      )}
      {feed.isFetchNextPageError && <Alert>More startups did not load. Try again.</Alert>}
      {meta && <p className="text-body-sm text-on-surface-muted">{meta.disclaimer}</p>}
    </div>
  );
}
