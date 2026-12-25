import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router";
import { TextField } from "@/components/ui/TextField";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { SelectField, TextArea } from "@/features/startups/components/StartupFields";
import { CvImport } from "../components/CvImport";
import { StepFrame, SubmitRow } from "../components/Bits";
import { INVESTOR_TYPES } from "../constants";
import { fieldErrorsOf, onboardingMessage } from "../errors";
import { useProfile, useSaveStep } from "../hooks";
import { buildLinksPayload, linkFieldErrors } from "../links";
import type { Education, ProfileView } from "../types";

const parseSkills = (s: string) => [...new Set(s.split(",").map((x) => x.trim()).filter(Boolean))];
type BackgroundField = "headline" | "background" | "skills" | "investor_type" | "linkedin" | "website" | "github";
type EducationRow = { institution: string; degree: string; year: string };

export function BackgroundPage() {
  const q = useProfile();
  if (q.isPending) return <Loading label="Loading your profile..." />;
  if (q.isError) return <LoadError error={q.error} onRetry={() => q.refetch()} what="Your profile" />;
  return <BackgroundForm key={q.data.role} view={q.data} />;
}

function BackgroundForm({ view }: { view: ProfileView }) {
  const p = view.profile;
  const investor = view.role === "investor";
  const founder = view.role === "founder";
  const navigate = useNavigate();
  const save = useSaveStep();
  const [draft, setDraft] = useState<Partial<Record<BackgroundField, string>>>({});
  const [educationDraft, setEducationDraft] = useState<EducationRow[] | null>(null);
  const v = {
    headline: p.headline ?? "",
    background: p.background ?? "",
    skills: (p.skills ?? []).join(", "),
    investor_type: p.investor_type ?? "",
    linkedin: p.links?.linkedin ?? "",
    website: p.links?.website ?? "",
    github: p.links?.github ?? "",
    ...draft,
  };
  const savedEducation = (p.education ?? []).map((e) => ({ institution: e.institution, degree: e.degree ?? "", year: e.year ? String(e.year) : "" }));
  const edu = educationDraft ?? savedEducation;
  const setEdu = (update: (rows: EducationRow[]) => EducationRow[]) => setEducationDraft((rows) => update(rows ?? savedEducation));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const set = (k: BackgroundField) => (e: { target: { value: string } }) => setDraft((s) => ({ ...s, [k]: e.target.value }));

  function clearImportedDraft(fields: string[]) {
    const imported = new Set(fields);
    if (imported.has("links")) {
      imported.add("linkedin");
      imported.add("website");
      imported.add("github");
    }
    setDraft((current) => Object.fromEntries(Object.entries(current).filter(([key]) => !imported.has(key))));
    if (imported.has("education")) setEducationDraft(null);
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setError(null);
    const local: Record<string, string> = {};
    if (!v.background.trim()) local.background = "Tell us a little about your background.";
    if (investor && !v.investor_type) local.investor_type = "Choose the type that fits you best.";
    if (!investor && !v.headline.trim()) local.headline = "Add a short headline.";
    if (!investor && parseSkills(v.skills).length === 0) local.skills = "Add at least one skill.";
    if (Object.keys(local).length) return setErrors(local);

    const links = buildLinksPayload({ linkedin: v.linkedin, website: v.website, github: v.github });
    const education: Education[] = edu.filter((x) => x.institution.trim()).map((x) => ({ institution: x.institution.trim(), degree: x.degree.trim(), ...(x.year ? { year: Number(x.year) } : {}) }));
    const values = investor ? { background: v.background.trim(), investor_type: v.investor_type } : { headline: v.headline.trim(), background: v.background.trim(), skills: parseSkills(v.skills), links, ...(founder ? { education } : {}) };
    try {
      await save.mutateAsync({ key: "background", values });
      navigate("/onboarding", { replace: true });
    } catch (err) {
      setErrors(fieldErrorsOf(err));
      setError(onboardingMessage(err));
    }
  }

  return (
    <StepFrame title="Your background" intro={investor ? "Help founders understand who you are as an investor." : "Tell investors and the community what you bring."} error={error}>
      {view.role !== "engineer" && <CvImport onApplied={clearImportedDraft} />}
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-5 sm:gap-6">
        {!investor && <TextField label="Headline" placeholder="Ex-Stripe engineer building treasury tools" maxLength={120} value={v.headline} onChange={set("headline")} error={errors.headline} />}
        <TextArea label="About you" rows={5} maxLength={2000} value={v.background} onChange={set("background")} error={errors.background} />
        {investor ? (
          <SelectField label="Investor type" placeholder="Choose type" options={INVESTOR_TYPES} value={v.investor_type} onChange={set("investor_type")} error={errors.investor_type} />
        ) : (
          <>
            <TextField label="Skills" hint="Separate with commas. Up to 30." placeholder="Product, Go-to-market, Python" value={v.skills} onChange={set("skills")} error={errors.skills} />
            {(() => {
              const linkErr = linkFieldErrors(errors.links);
              return (
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                  <TextField label="LinkedIn (optional)" placeholder="https://linkedin.com/in/..." value={v.linkedin} onChange={set("linkedin")} error={linkErr.linkedin} />
                  <TextField label="Website (optional)" placeholder="https://..." value={v.website} onChange={set("website")} error={linkErr.website} />
                  <TextField label="GitHub (optional)" placeholder="https://github.com/..." value={v.github} onChange={set("github")} error={linkErr.github} />
                </div>
              );
            })()}
          </>
        )}
        {founder && (
          <fieldset className="flex flex-col gap-3">
            <legend className="mb-2 font-label text-label-lg">Education (optional)</legend>
            {errors.education && <p className="text-body-sm text-error">{errors.education}</p>}
            {edu.map((row, i) => (
              <div key={i} className="grid grid-cols-1 gap-gutter-sm sm:grid-cols-[2fr_2fr_1fr_auto]">
                <TextField label="Institution" value={row.institution} onChange={(e) => setEdu((l) => l.map((x, j) => (j === i ? { ...x, institution: e.target.value } : x)))} />
                <TextField label="Degree" value={row.degree} onChange={(e) => setEdu((l) => l.map((x, j) => (j === i ? { ...x, degree: e.target.value } : x)))} />
                <TextField label="Year" inputMode="numeric" maxLength={4} value={row.year} onChange={(e) => setEdu((l) => l.map((x, j) => (j === i ? { ...x, year: e.target.value.replace(/\D/g, "") } : x)))} />
                <button type="button" className="min-h-11 w-fit self-end rounded px-2 font-label text-label-lg text-primary underline" onClick={() => setEdu((l) => l.filter((_, j) => j !== i))}>
                  Remove
                </button>
              </div>
            ))}
            {edu.length < 10 && (
              <button type="button" className="min-h-11 w-fit rounded px-2 font-label text-label-lg text-primary underline" onClick={() => setEdu((l) => [...l, { institution: "", degree: "", year: "" }])}>
                Add education
              </button>
            )}
          </fieldset>
        )}
        <SubmitRow label="Save and continue" busy={save.isPending} />
      </form>
    </StepFrame>
  );
}
