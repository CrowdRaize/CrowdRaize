import { useQuery } from "@tanstack/react-query";
import { Building2, ExternalLink, MapPin, User as UserIcon, Video } from "lucide-react";
import { Link, useParams } from "react-router";
import type { Education, PriorStartup } from "@/features/onboarding/types";
import { useAuthStore } from "@/stores/auth";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { INDUSTRY_LABEL, STAGE_LABEL } from "@/features/startups/constants";
import { formatUsd } from "@/features/startups/money";
import { api } from "@/lib/api";

export type PublicFounderProfile = {
  id: string;
  full_name: string;
  role: string;
  country: string | null;
  state: string;
  headline: string;
  background: string;
  skills: string[];
  education: Education[];
  startup_history: PriorStartup[];
  links: Record<string, string>;
  startups: Array<{
    id: string;
    name: string;
    tagline: string;
    industry: string;
    stage: string;
    status: string;
    funding_ask_minor: number | null;
    currency: string;
    equity_offered_pct: string | null;
    has_live_poc: boolean;
    published_at: string | null;
  }>;
};

const LINK_LABELS: Array<{ key: "linkedin" | "website" | "github"; label: string }> = [
  { key: "linkedin", label: "LinkedIn" },
  { key: "website", label: "Website" },
  { key: "github", label: "GitHub" },
];

/** Investor-facing founder profile page, reachable from startup discovery cards and pitch pages. */
export function FounderProfilePage() {
  const { userId = "" } = useParams();
  const role = useAuthStore((s) => s.me?.role);
  const q = useQuery({
    queryKey: ["users", "profile", userId],
    queryFn: () => api<PublicFounderProfile>(`/users/${userId}/profile`),
    enabled: !!userId,
  });

  if (q.isPending) return <Loading label="Loading founder profile..." />;
  if (q.isError) return <LoadError error={q.error} onRetry={() => void q.refetch()} what="Founder profile" />;

  const f = q.data;
  const location = [f.country, f.state].filter(Boolean).join(" · ");

  return (
    <div className="mx-auto flex w-full max-w-[1040px] flex-col gap-gutter-lg">
      <Link to={role === "investor" ? "/discover" : "/app"} className="w-fit font-label text-label-md text-primary hover:underline">
        {role === "investor" ? "← Back to startup discovery" : "← Back to dashboard"}
      </Link>

      <header className="flex flex-col gap-gutter-sm rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
        <div className="flex flex-wrap items-start justify-between gap-gutter-md">
          <div className="flex items-start gap-gutter-md">
            <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-primary text-on-primary">
              <UserIcon className="h-6 w-6" aria-hidden="true" />
            </span>
            <div>
              <h1 className="font-headline text-headline-md text-on-surface">{f.full_name}</h1>
              {f.headline && <p className="mt-0.5 text-body-lg text-on-surface">{f.headline}</p>}
              {location && (
                <p className="mt-1 inline-flex items-center gap-1 text-body-sm text-on-surface-muted">
                  <MapPin className="h-3.5 w-3.5" aria-hidden="true" /> {location}
                </p>
              )}
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            {LINK_LABELS.map(({ key, label }) =>
              f.links[key] ? (
                <a
                  key={key}
                  href={f.links[key]}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-md border border-outline-variant bg-surface px-3 py-1.5 font-label text-label-md text-primary hover:bg-surface-muted"
                >
                  <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" /> {label}
                </a>
              ) : null,
            )}
          </div>
        </div>
      </header>

      <div className="grid grid-cols-1 gap-gutter-lg lg:grid-cols-12">
        <section className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card lg:col-span-7">
          <h2 className="font-headline text-headline-sm text-on-surface">About the founder</h2>
          <p className="whitespace-pre-line text-body-md text-on-surface">{f.background || "No background summary provided."}</p>

          {f.skills.length > 0 && (
            <div>
              <h3 className="mb-1.5 font-label text-label-md text-on-surface-muted">Skills</h3>
              <div className="flex flex-wrap gap-1.5">
                {f.skills.map((skill) => (
                  <span key={skill} className="rounded-full bg-surface-muted px-2.5 py-0.5 font-label text-label-sm text-on-surface">
                    {skill}
                  </span>
                ))}
              </div>
            </div>
          )}

          {f.education.length > 0 && (
            <div>
              <h3 className="mb-1.5 font-label text-label-md text-on-surface-muted">Education</h3>
              <ul className="flex flex-col gap-1 text-body-sm">
                {f.education.map((ed, idx) => (
                  <li key={idx}>
                    <span className="font-medium text-on-surface">{ed.institution}</span>
                    {ed.degree && <span className="text-on-surface-muted"> · {ed.degree}</span>}
                    {ed.year && <span className="tabular-nums text-on-surface-muted"> ({ed.year})</span>}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {f.startup_history.length > 0 && (
            <div>
              <h3 className="mb-1.5 font-label text-label-md text-on-surface-muted">Prior startups</h3>
              <ul className="flex flex-col gap-1 text-body-sm">
                {f.startup_history.map((st, idx) => (
                  <li key={idx}>
                    <span className="font-medium text-on-surface">{st.name}</span>
                    {st.role && <span className="text-on-surface-muted"> · {st.role}</span>}
                    {st.outcome && <span className="text-on-surface-muted"> ({st.outcome})</span>}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>

        <section className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card lg:col-span-5">
          <h2 className="font-headline text-headline-sm text-on-surface">Listed startups</h2>
          {f.startups.length === 0 ? (
            <p className="text-body-sm text-on-surface-muted">No published startups in the marketplace yet.</p>
          ) : (
            <ul className="flex flex-col gap-gutter-sm">
              {f.startups.map((s) => (
                <li key={s.id} className="flex flex-col gap-2 rounded border border-outline-variant bg-surface p-gutter-md">
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="flex items-center gap-1.5 font-title text-title-md text-on-surface">
                      <Building2 className="h-4 w-4 shrink-0 text-primary" aria-hidden="true" />
                      {s.name}
                    </h3>
                    {s.has_live_poc && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-primary-container px-2 py-0.5 font-label text-label-sm text-on-primary-container">
                        <Video className="h-3 w-3" aria-hidden="true" /> Live demo
                      </span>
                    )}
                  </div>
                  <p className="text-body-sm text-on-surface-muted">
                    {INDUSTRY_LABEL[s.industry] ?? s.industry} · {STAGE_LABEL[s.stage] ?? s.stage} · {formatUsd(s.funding_ask_minor)}
                  </p>
                  {s.tagline && <p className="text-body-sm text-on-surface">{s.tagline}</p>}
                  <Link to={`/pitch/${s.id}`} className="w-fit font-label text-label-md text-primary hover:underline">
                    View startup and pitch →
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
