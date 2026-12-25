import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate, useOutletContext } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { applyFieldErrors } from "@/features/auth/errors";
import { INDUSTRIES, INDUSTRY_LABEL, STAGES, STAGE_LABEL } from "../constants";
import { SelectField, TextArea } from "../components/StartupFields";
import { startupMessage } from "../errors";
import { useDeleteStartup, useUpdateStartup } from "../hooks";
import { startupSchema, type StartupValues } from "./NewStartupPage";
import type { Startup } from "../types";

const Card = ({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) => (
  <section className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
    <div>
      <h2 className="font-headline text-headline-sm">{title}</h2>
      {note && <p className="text-body-md text-on-surface-muted">{note}</p>}
    </div>
    {children}
  </section>
);

function BasicsForm({ s }: { s: Startup }) {
  const update = useUpdateStartup(s.id);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm<StartupValues>({ resolver: zodResolver(startupSchema), defaultValues: { name: s.name, tagline: s.tagline, industry: s.industry, stage: s.stage } });
  const onSubmit = handleSubmit(async (v) => {
    setMsg(null);
    try {
      await update.mutateAsync({ version: s.version, name: v.name, tagline: v.tagline, industry: v.industry, stage: v.stage });
      setMsg({ ok: true, text: "Saved." });
    } catch (e) {
      if (!applyFieldErrors(e, setError)) setMsg({ ok: false, text: startupMessage(e) });
    }
  });
  return (
    <Card title="Basics" note="Shown on your pitch page.">
      {msg && <Alert tone={msg.ok ? "success" : "error"}>{msg.text}</Alert>}
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-gutter-md">
        <TextField label="Startup name" error={errors.name?.message} {...register("name")} />
        <TextArea label="Tagline" rows={2} error={errors.tagline?.message} {...register("tagline")} />
        <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-2">
          <SelectField label="Industry" options={INDUSTRIES.map((i) => [i, INDUSTRY_LABEL[i]!])} error={errors.industry?.message} {...register("industry")} />
          <SelectField label="Stage" options={STAGES.map((x) => [x, STAGE_LABEL[x]!])} error={errors.stage?.message} {...register("stage")} />
        </div>
        <Button type="submit" className="w-auto self-start" loading={isSubmitting} loadingLabel="Saving...">
          Save basics
        </Button>
      </form>
    </Card>
  );
}

function DeleteCard({ s }: { s: Startup }) {
  const del = useDeleteStartup(s.id);
  const navigate = useNavigate();
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (s.status !== "draft") return null;
  return (
    <Card title="Delete startup" note="Only drafts can be deleted. This cannot be undone.">
      {error && <Alert>{error}</Alert>}
      {!confirm ? (
        <Button type="button" variant="secondary" className="w-auto self-start" onClick={() => setConfirm(true)}>
          Delete this draft
        </Button>
      ) : (
        <div className="flex flex-wrap gap-gutter-sm">
          <Button
            type="button"
            className="w-auto bg-error hover:bg-error"
            loading={del.isPending}
            loadingLabel="Deleting..."
            onClick={async () => {
              try {
                await del.mutateAsync();
                navigate("/startups", { replace: true });
              } catch (e) {
                setError(startupMessage(e));
              }
            }}
          >
            Yes, delete {s.name}
          </Button>
          <Button type="button" variant="secondary" className="w-auto" onClick={() => setConfirm(false)}>
            Keep it
          </Button>
        </div>
      )}
    </Card>
  );
}

export function DetailsPage() {
  const s = useOutletContext<Startup>();
  return (
    <div className="flex flex-col gap-gutter-lg">
      <BasicsForm key={s.version} s={s} />
      <DeleteCard s={s} />
    </div>
  );
}
