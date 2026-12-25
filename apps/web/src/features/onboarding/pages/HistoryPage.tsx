import { Plus } from "lucide-react";
import { type FormEvent, useId, useState } from "react";
import { useNavigate } from "react-router";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { SelectField } from "@/features/startups/components/StartupFields";
import { cn } from "@/lib/cn";
import { StepFrame, SubmitRow } from "../components/Bits";
import { OUTCOMES } from "../constants";
import { fieldErrorsOf, onboardingMessage } from "../errors";
import { useProfile, useSaveStep } from "../hooks";
import type { PriorStartup } from "../types";

type Row = { name: string; role: string; years: string; outcome: string };
const EMPTY_STARTUP: Row = { name: "", role: "", years: "", outcome: "" };

export function HistoryPage() {
  const q = useProfile();
  if (q.isPending) return <Loading label="Loading your profile..." />;
  if (q.isError) return <LoadError error={q.error} onRetry={() => q.refetch()} what="Your profile" />;
  return <HistoryForm initial={q.data.profile.startup_history ?? null} />;
}

function HistoryForm({ initial }: { initial: PriorStartup[] | null }) {
  const navigate = useNavigate();
  const save = useSaveStep();
  // `null` = not answered yet, `[]` = answered "none". The backend treats these differently, so the choice is explicit.
  const [has, setHas] = useState<boolean | null>(initial === null ? null : initial.length > 0);
  const [rows, setRows] = useState<Row[]>((initial ?? []).map((s) => ({ name: s.name, role: s.role ?? "", years: s.years === undefined ? "" : String(s.years), outcome: s.outcome ?? "" })));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const historyErrorId = useId();
  const edit = (i: number, k: keyof Row, val: string) => setRows((l) => l.map((r, j) => (j === i ? { ...r, [k]: val } : r)));

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setError(null);
    if (has === null) return setError("Choose whether you have founded a startup before.");
    const list = has ? rows.filter((r) => r.name.trim()) : [];
    if (has && list.length === 0) return setErrors({ startup_history: "Add at least one startup, or choose \"No, this is my first\"." });
    const startup_history = list.map((r) => ({ name: r.name.trim(), role: r.role.trim(), ...(r.years ? { years: Number(r.years) } : {}), ...(r.outcome ? { outcome: r.outcome } : {}) }));
    try {
      await save.mutateAsync({ key: "startup_history", values: { startup_history } });
      navigate("/onboarding", { replace: true });
    } catch (err) {
      setErrors(fieldErrorsOf(err));
      setError(onboardingMessage(err));
    }
  }

  const choice = (value: boolean, label: string) => (
    <label className={cn("flex min-h-16 cursor-pointer items-center gap-3 rounded-md border px-4 py-3 font-label text-body-lg font-semibold transition-colors focus-within:ring-2 focus-within:ring-electric-blue focus-within:ring-offset-2", has === value ? "border-primary bg-primary-container text-primary" : "border-outline-variant bg-surface hover:border-outline")}>
      <input
        type="radio"
        name="has-history"
        className="h-5 w-5 shrink-0 accent-primary"
        checked={has === value}
        onChange={() => {
          setHas(value);
          if (value && rows.length === 0) setRows([EMPTY_STARTUP]);
        }}
      />
      {label}
    </label>
  );

  return (
    <StepFrame title="Startup history" intro="Share your founding experience so investors can understand your track record." error={error}>
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-5 sm:gap-6">
        <fieldset aria-describedby={errors.startup_history ? historyErrorId : undefined}>
          <legend className="mb-3 font-title text-title-md">Have you founded or co-founded a startup before?</legend>
          <div className="grid gap-3 sm:grid-cols-2">
            {choice(false, "No, this is my first")}
            {choice(true, "Yes, I have")}
          </div>
          {errors.startup_history && <p id={historyErrorId} role="alert" className="mt-2 text-body-sm text-error">{errors.startup_history}</p>}
        </fieldset>
        {has && (
          <div className="flex flex-col gap-4">
            {rows.map((r, i) => (
              <fieldset key={i} className="grid grid-cols-1 gap-4 rounded-md border border-outline-variant bg-surface p-4 sm:grid-cols-2">
                <legend className="px-2 font-title text-title-md">Startup {i + 1}</legend>
                <TextField label="Startup name" value={r.name} onChange={(e) => edit(i, "name", e.target.value)} />
                <TextField label="Your role" value={r.role} onChange={(e) => edit(i, "role", e.target.value)} />
                <TextField label="Years involved" inputMode="decimal" hint="0 to 60, in steps of 0.5" value={r.years} onChange={(e) => edit(i, "years", e.target.value)} />
                <SelectField id={`${historyErrorId}-outcome-${i}`} label="Outcome" placeholder="Choose outcome" options={OUTCOMES} value={r.outcome} onChange={(e) => edit(i, "outcome", e.target.value)} />
                <Button variant="ghost" className="w-auto justify-self-start px-2 text-primary" aria-label={`Remove startup ${i + 1}`} onClick={() => setRows((l) => l.filter((_, j) => j !== i))}>
                  Remove
                </Button>
              </fieldset>
            ))}
            {rows.length < 20 && (
              <Button variant="secondary" className="w-auto self-start" onClick={() => setRows((l) => [...l, EMPTY_STARTUP])}>
                <span className="inline-flex items-center gap-2"><Plus className="h-4 w-4" aria-hidden="true" /> Add a startup</span>
              </Button>
            )}
          </div>
        )}
        <SubmitRow label="Save and continue" busy={save.isPending} />
      </form>
    </StepFrame>
  );
}
