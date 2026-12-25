import { Briefcase, Calendar, Download, ExternalLink, Layers, Play, User } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { AiGeneratedLabel } from "@/features/platform/components/AiGeneratedLabel";
import { formatDate } from "@/features/platform/format";
import { cn } from "@/lib/cn";
import { getDownloadUrl } from "../api";
import { INDUSTRY_LABEL, KIND_LABEL, STAGE_LABEL } from "../constants";
import { startupMessage } from "../errors";
import { formatUsd } from "../money";
import type { PublicPitch } from "../types";
import { StatusBadge } from "./StatusBadge";

const label = (k: string) => k.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

/** Renders AI-structured answers (strings, lists, nested objects) without assuming a schema. Hidden `gaps` are shown as a note. */
function Value({ v }: { v: unknown }): React.ReactNode {
  if (v === null || v === undefined || v === "") return <span className="text-on-surface-muted">Not provided</span>;
  if (Array.isArray(v)) {
    return (
      <ul className="list-disc pl-5">
        {v.map((x, i) => (
          <li key={i}>
            <Value v={x} />
          </li>
        ))}
      </ul>
    );
  }
  if (typeof v === "object") {
    return (
      <dl className="flex flex-col gap-1">
        {Object.entries(v as Record<string, unknown>).map(([k, x]) => (
          <div key={k} className="flex flex-wrap gap-x-2">
            <dt className="text-on-surface-muted">{label(k)}:</dt>
            <dd>
              <Value v={x} />
            </dd>
          </div>
        ))}
      </dl>
    );
  }
  return <>{String(v)}</>;
}

function StepBody({ data }: { data: Record<string, unknown> }) {
  const { gaps, ...rest } = data;
  const missing = Array.isArray(gaps) ? (gaps as string[]) : [];
  return (
    <div className="flex flex-col gap-gutter-sm text-body-md">
      {Object.entries(rest).map(([k, v]) => (
        <div key={k}>
          <p className="font-label text-label-md text-on-surface-muted">{label(k)}</p>
          <Value v={v} />
        </div>
      ))}
      {missing.length > 0 && <p className="rounded bg-tertiary-container px-2 py-1 text-body-sm text-on-tertiary-container">Not covered: {missing.map(label).join(", ")}</p>}
    </div>
  );
}

const TABS = ["overview", "demo", "pitch", "round", "documents"] as const;
const TAB_LABEL = { overview: "Overview", demo: "Live demo", pitch: "Pitch deck", round: "Round terms", documents: "Documents" } as const;

/** Investor-facing pitch page (Stitch v2_10). `GET /startups/{id}/public` serves both investors and the owner's preview. */
export function PitchView({ data, actions }: { data: PublicPitch; actions?: ReactNode }) {
  const [tab, setTab] = useState<(typeof TABS)[number]>("overview");
  const [dlError, setDlError] = useState<string | null>(null);
  const s = data.startup;
  const filled = data.pitch.steps.filter((x) => x.structured || (x.text && x.text.trim().length > 0));
  const money = filled.find((x) => x.key === "funding_ask")?.structured as { use_of_funds?: Array<{ item: string; pct: string }> } | undefined;
  const impliedValuation =
    s.funding_ask_minor && s.equity_offered_pct && Number.parseFloat(s.equity_offered_pct) > 0
      ? Math.round((s.funding_ask_minor * 100) / Number.parseFloat(s.equity_offered_pct))
      : null;
  const demoUrl = s.live_demo_url || data.poc_url;
  const overviewSteps = filled.filter((x) => x.key === "problem" || x.key === "solution").slice(0, 2);

  return (
    <div className="mx-auto flex w-full max-w-[1080px] flex-col gap-gutter-lg">
      {data.preview && <Alert tone="info" title="Preview">Only you can see this. Publish your startup to make it visible to investors.</Alert>}
      <header className="flex flex-col gap-gutter-sm rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 flex-col gap-gutter-sm">
          <h1 className="font-headline text-headline-md">{s.name}</h1>
          {s.tagline && <p className="text-body-lg text-on-surface-muted">{s.tagline}</p>}
          <div className="flex flex-wrap items-center gap-gutter-xs">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-outline-variant bg-surface-muted px-2.5 py-0.5 font-label text-label-sm text-on-surface">
              <Briefcase className="h-3.5 w-3.5 text-on-surface-muted" aria-hidden="true" />
              {INDUSTRY_LABEL[s.industry] ?? s.industry}
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-outline-variant bg-surface-muted px-2.5 py-0.5 font-label text-label-sm text-on-surface">
              <Layers className="h-3.5 w-3.5 text-on-surface-muted" aria-hidden="true" />
              {STAGE_LABEL[s.stage] ?? s.stage}
            </span>
            {s.published_at && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-outline-variant bg-surface-muted px-2.5 py-0.5 font-label text-label-sm text-on-surface-muted">
                <Calendar className="h-3.5 w-3.5" aria-hidden="true" />
                Published {formatDate(s.published_at)}
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-gutter-xs">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-outline-variant bg-surface-muted px-2.5 py-0.5 font-label text-label-sm text-on-surface">
              <User className="h-3.5 w-3.5 text-on-surface-muted" aria-hidden="true" />
              Founder:{" "}
              {s.owner.id ? (
                <Link to={`/founders/${s.owner.id}`} className="text-primary hover:underline">
                  {s.owner.display_name}
                </Link>
              ) : (
                s.owner.display_name
              )}
            </span>
            {s.owner.links?.linkedin && (
              <a
                href={s.owner.links.linkedin}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 rounded-full border border-outline-variant bg-surface-muted px-2.5 py-0.5 font-label text-label-sm text-primary hover:bg-surface-card hover:underline"
              >
                <ExternalLink className="h-3 w-3" aria-hidden="true" /> LinkedIn
              </a>
            )}
            {s.owner.links?.website && (
              <a
                href={s.owner.links.website}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 rounded-full border border-outline-variant bg-surface-muted px-2.5 py-0.5 font-label text-label-sm text-on-surface-muted hover:text-primary hover:underline"
              >
                <ExternalLink className="h-3 w-3" aria-hidden="true" /> Website
              </a>
            )}
            {s.owner.links?.github && (
              <a
                href={s.owner.links.github}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 rounded-full border border-outline-variant bg-surface-muted px-2.5 py-0.5 font-label text-label-sm text-on-surface-muted hover:text-primary hover:underline"
              >
                <ExternalLink className="h-3 w-3" aria-hidden="true" /> GitHub
              </a>
            )}
          </div>
        </div>
        {(data.preview || actions) && (
          <div className="flex shrink-0 flex-col items-start gap-gutter-sm sm:items-end">
            {data.preview && <StatusBadge status={s.status} />}
            {actions}
          </div>
        )}
      </header>

      <div role="tablist" aria-label="Pitch sections" className="flex w-fit flex-wrap gap-1 rounded bg-surface-muted p-1">
        {TABS.filter((t) => t !== "demo" || Boolean(demoUrl)).map((t) => (
          <button key={t} role="tab" type="button" aria-selected={tab === t} onClick={() => setTab(t)} className={cn("rounded px-3 py-1.5 font-label text-label-md", tab === t ? "bg-surface-card text-on-surface shadow-card" : "text-on-surface-muted")}>
            {TAB_LABEL[t]}
          </button>
        ))}
      </div>

      <section role="tabpanel" className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
        {tab === "overview" && (
          <>
            <h2 className="font-headline text-headline-sm">Company overview</h2>
            <dl className="grid grid-cols-1 gap-gutter-sm rounded border border-outline-variant bg-surface p-gutter-md tabular-nums sm:grid-cols-3">
              <div>
                <dt className="font-label text-label-sm text-on-surface-muted">Funding ask</dt>
                <dd className="font-headline text-headline-sm">{formatUsd(s.funding_ask_minor)}</dd>
              </div>
              <div>
                <dt className="font-label text-label-sm text-on-surface-muted">Offered equity</dt>
                <dd className="font-headline text-headline-sm">{s.equity_offered_pct ? `${s.equity_offered_pct}%` : "Not set"}</dd>
              </div>
              <div>
                <dt className="font-label text-label-sm text-on-surface-muted">Implied valuation</dt>
                <dd className="font-headline text-headline-sm">{impliedValuation ? formatUsd(impliedValuation) : "—"}</dd>
              </div>
            </dl>
            {filled.length === 0 && <p className="text-body-md text-on-surface-muted">The pitch has not been written yet.</p>}
            {overviewSteps.map((x) => (
              <article key={x.key} className="rounded border border-outline-variant bg-surface p-gutter-md">
                <h3 className="mb-1.5 font-title text-title-sm">{x.title}</h3>
                {x.structured ? <StepBody data={x.structured} /> : <p className="whitespace-pre-wrap text-body-md">{x.text}</p>}
              </article>
            ))}
            {data.ai_analysis && (
              <div className="flex flex-col gap-gutter-sm rounded border border-outline-variant bg-surface p-gutter-md">
                <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
                  <p className="font-title text-title-md">AI feasibility: {data.ai_analysis.score}/100 · {label(data.ai_analysis.verdict)}</p>
                  <AiGeneratedLabel />
                </div>
                <ul className="list-disc pl-5 text-body-md">
                  {data.ai_analysis.highlights.map((h, i) => (
                    <li key={i}>
                      <strong>{h.type === "strength" ? "Strength" : "Concern"}:</strong> {h.text}
                    </li>
                  ))}
                </ul>
                <p className="text-body-sm text-on-surface-muted">Information only. This is not investment advice.</p>
              </div>
            )}
            {demoUrl && (
              <div className="flex flex-wrap items-center justify-between gap-gutter-sm rounded border border-outline-variant bg-surface p-gutter-md">
                <div className="flex flex-col gap-0.5">
                  <p className="font-title text-title-sm">Interactive live demo</p>
                  <p className="font-mono text-body-sm text-on-surface-muted">{demoUrl}</p>
                </div>
                <div className="flex flex-wrap items-center gap-gutter-sm">
                  <button
                    type="button"
                    onClick={() => setTab("demo")}
                    className="inline-flex items-center gap-1.5 rounded bg-primary px-3 py-1.5 font-label text-label-md text-on-primary hover:bg-primary-hover"
                  >
                    <Play className="h-3.5 w-3.5" aria-hidden="true" /> Preview here
                  </button>
                  <a
                    href={demoUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 rounded border border-outline-variant bg-surface-card px-3 py-1.5 font-label text-label-md text-primary hover:bg-surface-muted"
                  >
                    Open live demo <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                  </a>
                </div>
              </div>
            )}
          </>
        )}
        {tab === "demo" && demoUrl && (
          <>
            <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
              <div>
                <h2 className="font-headline text-headline-sm">Interactive live demo</h2>
                <p className="font-mono text-body-sm text-on-surface-muted">{demoUrl}</p>
              </div>
              <a
                href={demoUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 rounded border border-outline-variant bg-surface px-3 py-1.5 font-label text-label-md text-primary hover:bg-surface-muted"
              >
                Open in new tab <ExternalLink className="h-4 w-4" aria-hidden="true" />
              </a>
            </div>
            <iframe
              src={demoUrl}
              title={`${s.name} live demo`}
              className="h-[680px] w-full rounded border border-outline-variant bg-surface"
              sandbox="allow-scripts allow-same-origin allow-forms allow-popups"
            />
          </>
        )}
        {tab === "pitch" && (
          <>
            <h2 className="font-headline text-headline-sm">Investor pitch</h2>
            {filled.length === 0 && <p className="text-body-md text-on-surface-muted">Nothing to show yet.</p>}
            {filled
              .filter((x) => x.key !== "funding_ask" && x.key !== "equity_offered")
              .map((x) => (
                <article key={x.key} className="rounded border border-outline-variant bg-surface p-gutter-md">
                  <h3 className="mb-2 font-title text-title-md">{x.title}</h3>
                  {x.structured ? <StepBody data={x.structured} /> : <p className="whitespace-pre-wrap text-body-md">{x.text}</p>}
                </article>
              ))}
          </>
        )}
        {tab === "round" && (
          <>
            <h2 className="font-headline text-headline-sm">Funding requirements and round info</h2>
            <dl className="grid grid-cols-1 gap-gutter-md tabular-nums sm:grid-cols-2">
              <div className="rounded border border-outline-variant bg-surface p-gutter-md">
                <dt className="text-body-sm text-on-surface-muted">Raising</dt>
                <dd className="font-headline text-headline-sm">{formatUsd(s.funding_ask_minor)}</dd>
              </div>
              <div className="rounded border border-outline-variant bg-surface p-gutter-md">
                <dt className="text-body-sm text-on-surface-muted">Equity offered</dt>
                <dd className="font-headline text-headline-sm">{s.equity_offered_pct ? `${s.equity_offered_pct}%` : "Not set"}</dd>
              </div>
            </dl>
            {money?.use_of_funds && money.use_of_funds.length > 0 && (
              <div>
                <h3 className="mb-1 font-title text-title-md">Use of funds</h3>
                <ul className="text-body-md tabular-nums">
                  {money.use_of_funds.map((u) => (
                    <li key={u.item} className="flex justify-between border-b border-outline-variant py-1">
                      <span>{u.item}</span>
                      <span>{u.pct}%</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <p className="text-body-sm text-on-surface-muted">All amounts in USD. Funds are released against milestones as a Held Payment.</p>
          </>
        )}
        {tab === "documents" && (
          <>
            <h2 className="font-headline text-headline-sm">Supporting materials</h2>
            {dlError && <Alert>{dlError}</Alert>}
            {data.documents.length === 0 && <p className="text-body-md text-on-surface-muted">No documents are available yet.</p>}
            <ul className="flex flex-col gap-gutter-sm">
              {data.documents.map((d) => (
                <li key={d.id} className="flex flex-wrap items-center justify-between gap-gutter-sm rounded border border-outline-variant bg-surface p-gutter-md">
                  <span className="flex flex-col">
                    <span className="font-title text-title-md">{KIND_LABEL[d.kind].title}</span>
                    <span className="text-body-sm text-on-surface-muted">Version {d.version} · {formatDate(d.created_at)} · AI-generated</span>
                  </span>
                  <button
                    type="button"
                    className="inline-flex items-center gap-1.5 rounded border border-outline-variant px-3 py-1.5 font-label text-label-md hover:bg-surface-muted"
                    onClick={async () => {
                      setDlError(null);
                      try {
                        window.open((await getDownloadUrl(d.id)).url, "_blank", "noopener");
                      } catch (e) {
                        setDlError(startupMessage(e));
                      }
                    }}
                  >
                    <Download className="h-4 w-4" aria-hidden="true" /> Download
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}
      </section>
    </div>
  );
}
