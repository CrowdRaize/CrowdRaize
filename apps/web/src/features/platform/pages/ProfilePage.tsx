import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Building2, CheckCircle2, ExternalLink, Globe, Mail, Pencil, ShieldCheck, User as UserIcon } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link } from "react-router";
import { ROLE_LABEL } from "@/app/nav";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { patchProfile } from "@/features/onboarding/api";
import { INVESTOR_TYPES, US_STATES, countryOptions } from "@/features/onboarding/constants";
import { fieldErrorsOf, onboardingMessage } from "@/features/onboarding/errors";
import { k as onboardingKeys, useProfile } from "@/features/onboarding/hooks";
import type { ProfileValues, ProfileView } from "@/features/onboarding/types";
import { formatDate } from "@/features/platform/format";
import { buildLinksPayload, linkFieldErrors } from "@/features/onboarding/links";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { SelectField, TextArea } from "@/features/startups/components/StartupFields";
import { StatusBadge } from "@/features/startups/components/StatusBadge";
import { INDUSTRY_LABEL, STAGE_LABEL } from "@/features/startups/constants";
import { useStartups } from "@/features/startups/hooks";
import { formatUsd } from "@/features/startups/money";
import { reloadMe } from "@/lib/session";
import { useAuthStore } from "@/stores/auth";

const COUNTRIES = countryOptions();
const STATE_OPTIONS: Array<[string, string]> = US_STATES.map((s) => [s, s]);
const parseSkills = (s: string) => [...new Set(s.split(",").map((x) => x.trim()).filter(Boolean))];
const LINK_LABELS: Array<{ key: "linkedin" | "website" | "github"; label: string }> = [
  { key: "linkedin", label: "LinkedIn" },
  { key: "website", label: "Website" },
  { key: "github", label: "GitHub" },
];

function EditProfileForm({ view, onDone }: { view: ProfileView; onDone: () => void }) {
  const qc = useQueryClient();
  const p = view.profile;
  const investor = view.role === "investor";
  const [form, setForm] = useState({
    full_name: p.full_name ?? "",
    country: p.country ?? "",
    state: p.state ?? "",
    phone: p.phone ?? "",
    headline: p.headline ?? "",
    background: p.background ?? "",
    skills: (p.skills ?? []).join(", "),
    linkedin: p.links?.linkedin ?? "",
    website: p.links?.website ?? "",
    github: p.links?.github ?? "",
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: async (values: ProfileValues) => {
      const updated = await patchProfile(values);
      await reloadMe();
      return updated;
    },
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: onboardingKeys.profile });
      onDone();
    },
  });

  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((s) => ({ ...s, [k]: e.target.value }));

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setError(null);

    const links = buildLinksPayload({ linkedin: form.linkedin, website: form.website, github: form.github });
    const values: ProfileValues = {
      full_name: form.full_name.trim(),
      country: form.country || null,
      state: form.country === "US" ? form.state : "",
      phone: form.phone.trim() || null,
      background: form.background.trim(),
      ...(!investor
        ? {
            headline: form.headline.trim(),
            skills: parseSkills(form.skills),
            links,
          }
        : {}),
    };

    try {
      await save.mutateAsync(values);
    } catch (err) {
      setErrors(fieldErrorsOf(err));
      setError(onboardingMessage(err));
    }
  }

  return (
    <form onSubmit={(e) => void onSubmit(e)} noValidate className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
      <div className="flex items-center justify-between gap-gutter-sm">
        <h2 className="font-headline text-headline-sm">Edit personal & profile details</h2>
        <button type="button" onClick={onDone} className="font-label text-label-md text-on-surface-muted hover:text-on-surface">
          Cancel
        </button>
      </div>
      {error && <Alert>{error}</Alert>}
      <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-2">
        <TextField label="Full name" value={form.full_name} onChange={set("full_name")} error={errors.full_name} />
        <TextField label="Phone" placeholder="+14155550123" value={form.phone} onChange={set("phone")} error={errors.phone} />
        <SelectField label="Country" placeholder="Select country" options={COUNTRIES} value={form.country} onChange={set("country")} error={errors.country} />
        {form.country === "US" && <SelectField label="State" placeholder="Select state" options={STATE_OPTIONS} value={form.state} onChange={set("state")} error={errors.state} />}
      </div>
      {!investor && <TextField label="Headline" maxLength={120} value={form.headline} onChange={set("headline")} error={errors.headline} />}
      <TextArea label="About you" rows={4} maxLength={2000} value={form.background} onChange={set("background")} error={errors.background} />
      {!investor && (
        <>
          <TextField label="Skills" hint="Separate with commas. Up to 30." value={form.skills} onChange={set("skills")} error={errors.skills} />
          {(() => {
            const linkErr = linkFieldErrors(errors.links);
            return (
              <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-3">
                <TextField label="LinkedIn" placeholder="https://linkedin.com/in/..." value={form.linkedin} onChange={set("linkedin")} error={linkErr.linkedin} />
                <TextField label="Website" placeholder="https://..." value={form.website} onChange={set("website")} error={linkErr.website} />
                <TextField label="GitHub" placeholder="https://github.com/..." value={form.github} onChange={set("github")} error={linkErr.github} />
              </div>
            );
          })()}
        </>
      )}
      <div className="flex justify-end gap-gutter-sm border-t border-outline-variant pt-gutter-md">
        <Button type="button" variant="secondary" className="w-auto" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" className="w-auto" loading={save.isPending} loadingLabel="Saving...">
          Save profile
        </Button>
      </div>
    </form>
  );
}

/** Signed-in account & personal profile page: name, linked email, personal details, social links, and founder startups. */
export function ProfilePage() {
  const me = useAuthStore((s) => s.me)!;
  const hasOnboardingProfile = me.role === "founder" || me.role === "investor" || me.role === "engineer";
  const isFounder = me.role === "founder";
  const profileQ = useProfile();
  const startupsQ = useStartups();
  const [editing, setEditing] = useState(false);

  const p = hasOnboardingProfile ? profileQ.data?.profile : undefined;
  const startups = isFounder ? (startupsQ.data?.pages.flatMap((pg) => pg.results) ?? []) : [];
  const listedStartups = startups.filter((s) => s.status === "published" || s.status === "funded");
  const investorTypeLabel = p?.investor_type ? (INVESTOR_TYPES.find(([k]) => k === p.investor_type)?.[1] ?? p.investor_type) : null;

  return (
    <div className="mx-auto flex w-full max-w-[1040px] flex-col gap-gutter-lg">
      <header className="flex flex-wrap items-center justify-between gap-gutter-sm rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
        <div className="flex items-start gap-gutter-md">
          <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-primary font-headline text-headline-sm text-on-primary">
            <UserIcon className="h-6 w-6" aria-hidden="true" />
          </span>
          <div>
            <div className="flex flex-wrap items-center gap-gutter-sm">
              <h1 className="font-headline text-headline-md text-on-surface">{me.full_name}</h1>
              <span className="rounded-full bg-primary-container px-2.5 py-0.5 font-label text-label-sm text-on-primary-container">{ROLE_LABEL[me.role]}</span>
            </div>
            <p className="mt-1 flex flex-wrap items-center gap-2 text-body-md text-on-surface-muted">
              <Mail className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{me.email}</span>
              {me.email_verified_at && (
                <span className="inline-flex items-center gap-1 rounded-full bg-[#19A89A]/15 px-2 py-0.5 font-label text-label-sm text-[#006A61]">
                  <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" /> Verified email
                </span>
              )}
            </p>
            {p?.headline && <p className="mt-1 text-body-md text-on-surface">{p.headline}</p>}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-gutter-sm">
          {isFounder && listedStartups.length > 0 && (
            <Link to={`/founders/${me.id}`} className="inline-flex items-center gap-1.5 rounded-md border border-primary px-gutter-md py-2 font-label text-label-md text-primary hover:bg-primary hover:text-on-primary">
              <Globe className="h-4 w-4" aria-hidden="true" /> Public founder profile
            </Link>
          )}
          {hasOnboardingProfile && profileQ.data && !editing && (
            <Button type="button" variant="secondary" className="w-auto" onClick={() => setEditing(true)}>
              <Pencil className="h-4 w-4" aria-hidden="true" /> Edit profile
            </Button>
          )}
        </div>
      </header>

      {hasOnboardingProfile && profileQ.isPending && <Loading label="Loading personal details..." />}
      {hasOnboardingProfile && profileQ.isError && <LoadError error={profileQ.error} onRetry={() => void profileQ.refetch()} what="Your profile" />}

      {editing && profileQ.data && <EditProfileForm view={profileQ.data} onDone={() => setEditing(false)} />}

      {!editing && p && (
        <div className="grid grid-cols-1 gap-gutter-lg lg:grid-cols-12">
          <section className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card lg:col-span-5">
            <h2 className="font-headline text-headline-sm text-on-surface">Personal details</h2>
            <dl className="grid grid-cols-1 gap-gutter-sm text-body-sm tabular-nums">
              <div className="flex justify-between gap-2 border-b border-outline-variant pb-2">
                <dt className="text-on-surface-muted">Account status</dt>
                <dd className="inline-flex items-center gap-1 font-medium text-on-surface">
                  <ShieldCheck className="h-3.5 w-3.5 text-[#006A61]" aria-hidden="true" /> {me.status.replace(/_/g, " ")}
                </dd>
              </div>
              <div className="flex justify-between gap-2 border-b border-outline-variant pb-2">
                <dt className="text-on-surface-muted">Linked email</dt>
                <dd className="truncate font-medium text-on-surface">{me.email}</dd>
              </div>
              <div className="flex justify-between gap-2 border-b border-outline-variant pb-2">
                <dt className="text-on-surface-muted">Location</dt>
                <dd className="font-medium text-on-surface">{[p.country, p.state].filter(Boolean).join(" · ") || "Not set"}</dd>
              </div>
              <div className="flex justify-between gap-2 border-b border-outline-variant pb-2">
                <dt className="text-on-surface-muted">Phone</dt>
                <dd className="font-medium text-on-surface">{p.phone || "Not set"}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-on-surface-muted">Date of birth</dt>
                <dd className="font-medium text-on-surface">{p.date_of_birth ? formatDate(p.date_of_birth) : "Not set"}</dd>
              </div>
            </dl>

            {me.role !== "investor" && (
              <div className="border-t border-outline-variant pt-gutter-md">
                <h3 className="mb-2 font-label text-label-md text-on-surface">Social & profile links</h3>
                {LINK_LABELS.some(({ key }) => p.links?.[key]) ? (
                  <ul className="flex flex-col gap-1.5 text-body-sm">
                    {LINK_LABELS.map(({ key, label }) =>
                      p.links?.[key] ? (
                        <li key={key}>
                          <a href={p.links[key]} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1.5 font-label text-label-md text-primary hover:underline">
                            <ExternalLink className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                            {label}: {p.links[key]}
                          </a>
                        </li>
                      ) : null,
                    )}
                  </ul>
                ) : (
                  <p className="text-body-sm text-on-surface-muted">No LinkedIn or social links added yet.</p>
                )}
              </div>
            )}
          </section>

          <section className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card lg:col-span-7">
            <h2 className="font-headline text-headline-sm text-on-surface">Background & experience</h2>
            {investorTypeLabel && (
              <p className="text-body-sm">
                <span className="text-on-surface-muted">Investor type:</span> <span className="font-medium text-on-surface">{investorTypeLabel}</span>
              </p>
            )}
            <p className="whitespace-pre-line text-body-md text-on-surface">{p.background || "No background summary added yet."}</p>

            {p.skills && p.skills.length > 0 && (
              <div>
                <h3 className="mb-1.5 font-label text-label-md text-on-surface-muted">Skills</h3>
                <div className="flex flex-wrap gap-1.5">
                  {p.skills.map((skill) => (
                    <span key={skill} className="rounded-full bg-surface-muted px-2.5 py-0.5 font-label text-label-sm text-on-surface">
                      {skill}
                    </span>
                  ))}
                </div>
              </div>
            )}

            {p.education && p.education.length > 0 && (
              <div>
                <h3 className="mb-1.5 font-label text-label-md text-on-surface-muted">Education</h3>
                <ul className="flex flex-col gap-1 text-body-sm">
                  {p.education.map((ed, idx) => (
                    <li key={idx}>
                      <span className="font-medium text-on-surface">{ed.institution}</span>
                      {ed.degree && <span className="text-on-surface-muted"> · {ed.degree}</span>}
                      {ed.year && <span className="tabular-nums text-on-surface-muted"> ({ed.year})</span>}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {p.startup_history && p.startup_history.length > 0 && (
              <div>
                <h3 className="mb-1.5 font-label text-label-md text-on-surface-muted">Prior startups</h3>
                <ul className="flex flex-col gap-1 text-body-sm">
                  {p.startup_history.map((st, idx) => (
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
        </div>
      )}

      {isFounder && (
        <section className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
          <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
            <div>
              <h2 className="font-headline text-headline-sm text-on-surface">Listed startups in marketplace</h2>
              <p className="text-body-sm text-on-surface-muted">Published startups link your founder profile so investors can view your background and social links.</p>
            </div>
            <Link to="/startups" className="font-label text-label-md text-primary hover:underline">
              Manage in Pitch Studio →
            </Link>
          </div>

          {startupsQ.isPending ? (
            <Loading label="Loading your startups..." />
          ) : startupsQ.isError ? (
            <LoadError error={startupsQ.error} onRetry={() => void startupsQ.refetch()} what="Your startups" />
          ) : startups.length === 0 ? (
            <p className="text-body-sm text-on-surface-muted">You have not created a startup yet.</p>
          ) : (
            <div className="grid grid-cols-1 gap-gutter-md md:grid-cols-2">
              {startups.map((s) => {
                const isPublic = s.status === "published" || s.status === "funded";
                return (
                  <article key={s.id} className="flex flex-col justify-between gap-gutter-sm rounded border border-outline-variant bg-surface p-gutter-md">
                    <div className="flex flex-col gap-1">
                      <div className="flex items-start justify-between gap-2">
                        <h3 className="flex items-center gap-1.5 font-title text-title-md text-on-surface">
                          <Building2 className="h-4 w-4 shrink-0 text-primary" aria-hidden="true" />
                          {s.name}
                        </h3>
                        <StatusBadge status={s.status} />
                      </div>
                      <p className="text-body-sm text-on-surface-muted">
                        {INDUSTRY_LABEL[s.industry] ?? s.industry} · {STAGE_LABEL[s.stage] ?? s.stage} · {formatUsd(s.funding_ask_minor)}
                      </p>
                      {s.tagline && <p className="text-body-sm text-on-surface">{s.tagline}</p>}
                    </div>
                    <div className="flex flex-wrap items-center gap-gutter-sm border-t border-outline-variant pt-2">
                      <Link to={`/startups/${s.id}`} className="font-label text-label-md text-primary hover:underline">
                        Open studio
                      </Link>
                      {isPublic && (
                        <Link to={`/pitch/${s.id}`} className="font-label text-label-md text-[#006A61] hover:underline">
                          View marketplace listing →
                        </Link>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
