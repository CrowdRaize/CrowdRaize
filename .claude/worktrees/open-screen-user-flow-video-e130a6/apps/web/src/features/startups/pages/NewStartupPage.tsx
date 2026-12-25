import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate } from "react-router";
import { z } from "zod";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { applyFieldErrors } from "@/features/auth/errors";
import { INDUSTRIES, INDUSTRY_LABEL, STAGES, STAGE_LABEL } from "../constants";
import { SelectField, TextArea } from "../components/StartupFields";
import { useCreateStartup } from "../hooks";
import { startupMessage } from "../errors";

export const startupSchema = z.object({
  name: z.string().trim().min(1, "Enter your startup's name.").max(200),
  tagline: z.string().trim().max(500, "Keep the tagline under 500 characters."),
  industry: z.string().min(1, "Choose an industry."),
  stage: z.string().min(1, "Choose a stage."),
});
export type StartupValues = z.infer<typeof startupSchema>;

/** Step 1 of the wizard (Stitch v2_07): the entity profile. The AI pitch builder follows. */
export function NewStartupPage() {
  const navigate = useNavigate();
  const create = useCreateStartup();
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, setError: setField, formState: { errors, isSubmitting } } = useForm<StartupValues>({ resolver: zodResolver(startupSchema), defaultValues: { name: "", tagline: "", industry: "", stage: "" } });

  const onSubmit = handleSubmit(async (v) => {
    setError(null);
    try {
      const s = await create.mutateAsync({ name: v.name, tagline: v.tagline || undefined, industry: v.industry, stage: v.stage });
      navigate(`/startups/${s.id}/pitch`, { replace: true });
    } catch (e) {
      if (!applyFieldErrors(e, setField)) setError(startupMessage(e));
    }
  });

  return (
    <div className="mx-auto flex w-full max-w-[920px] flex-col gap-gutter-lg">
      <Link to="/startups" className="w-fit font-label text-label-md text-primary hover:underline">
        ← Your startups
      </Link>
      <ol className="grid grid-cols-2 gap-gutter-sm sm:grid-cols-4" aria-label="Pitch wizard steps">
        {["1. Entity profile", "2. AI pitch builder", "3. Validation check", "4. Publish live"].map((s, i) => (
          <li key={s} aria-current={i === 0 ? "step" : undefined} className={`rounded p-2.5 font-label text-label-md ${i === 0 ? "bg-primary text-on-primary" : "bg-surface-muted text-on-surface-muted"}`}>
            {s}
          </li>
        ))}
      </ol>
      <section className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
        <div>
          <h1 className="font-headline text-headline-sm">Create your startup</h1>
          <p className="text-body-md text-on-surface-muted">These basics appear on your pitch page. You can change them later; funding details come from your pitch.</p>
        </div>
        {error && <Alert>{error}</Alert>}
        <form onSubmit={onSubmit} noValidate className="flex flex-col gap-gutter-md">
          <TextField label="Startup name" placeholder="LedgerMesh AI" error={errors.name?.message} {...register("name")} />
          <TextArea label="Tagline (optional)" rows={2} placeholder="One sentence on what you do" error={errors.tagline?.message} {...register("tagline")} />
          <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-2">
            <SelectField label="Industry" placeholder="Choose industry" options={INDUSTRIES.map((i) => [i, INDUSTRY_LABEL[i]!])} error={errors.industry?.message} {...register("industry")} />
            <SelectField label="Stage" placeholder="Choose stage" options={STAGES.map((s) => [s, STAGE_LABEL[s]!])} error={errors.stage?.message} {...register("stage")} />
          </div>
          <Button type="submit" loading={isSubmitting} loadingLabel="Creating startup...">
            Create startup and start pitch
          </Button>
        </form>
      </section>
    </div>
  );
}
