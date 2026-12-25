import { type FormEvent, useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { Chips } from "@/features/onboarding/components/Bits";
import { INDUSTRIES, INDUSTRY_LABEL, RISK, STAGES, STAGE_LABEL } from "@/features/onboarding/constants";
import { fieldErrorsOf, onboardingMessage } from "@/features/onboarding/errors";
import { SelectField } from "@/features/startups/components/StartupFields";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { minorToInput, parseUsdToMinor } from "@/features/startups/money";
import { usePreferences, useSavePreferences } from "../hooks";
import type { MatchingPreferences } from "../types";

/** What the match percentage is based on. Saving recomputes the scores, so the feed re-ranks itself. */
export function PreferencesPanel({ onDone }: { onDone: () => void }) {
  const q = usePreferences(true);
  if (q.isPending) return <Loading label="Loading your preferences..." />;
  if (q.isError) return <LoadError error={q.error} onRetry={() => q.refetch()} what="Your preferences" />;
  return <Form initial={q.data} onDone={onDone} />;
}

function Form({ initial, onDone }: { initial: MatchingPreferences; onDone: () => void }) {
  const save = useSavePreferences();
  const [industries, setIndustries] = useState(initial.industries);
  const [stages, setStages] = useState(initial.stages);
  const [min, setMin] = useState(initial.ticket_min_minor ? minorToInput(initial.ticket_min_minor) : "");
  const [max, setMax] = useState(initial.ticket_max_minor ? minorToInput(initial.ticket_max_minor) : "");
  const [risk, setRisk] = useState(initial.risk_appetite ?? "");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const lo = parseUsdToMinor(min);
    const hi = parseUsdToMinor(max);
    const local: Record<string, string> = {};
    if (industries.length === 0) local.industries = "Choose at least one industry.";
    if (stages.length === 0) local.stages = "Choose at least one stage.";
    if (lo === null) local.ticket_min_minor = "Enter an amount in USD, for example 25,000.";
    if (hi === null) local.ticket_max_minor = "Enter an amount in USD, for example 250,000.";
    if (lo !== null && hi !== null && hi < lo) local.ticket_max_minor = "Maximum must be at least the minimum.";
    if (!risk) local.risk_appetite = "Choose your risk appetite.";
    setErrors(local);
    if (Object.keys(local).length) return;
    try {
      await save.mutateAsync({ industries, stages, ticket_min_minor: lo, ticket_max_minor: hi, currency: "USD", risk_appetite: risk });
      onDone();
    } catch (err) {
      setErrors(fieldErrorsOf(err));
      setError(onboardingMessage(err));
    }
  }

  return (
    <form onSubmit={submit} noValidate aria-label="Matching preferences" className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg">
      <div>
        <h2 className="font-headline text-headline-sm">Your matching preferences</h2>
        <p className="text-body-sm text-on-surface-muted">Match percentages reflect these preferences only. Amounts are in US dollars.</p>
      </div>
      {error && <Alert>{error}</Alert>}
      <Chips label="Industries" options={INDUSTRIES.map((i) => [i, INDUSTRY_LABEL[i]!])} value={industries} onChange={setIndustries} error={errors.industries} max={10} />
      <Chips label="Stages" options={STAGES.map((s) => [s, STAGE_LABEL[s]!])} value={stages} onChange={setStages} error={errors.stages} />
      <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-3">
        <TextField label="Smallest cheque (USD)" inputMode="decimal" placeholder="25,000" value={min} onChange={(e) => setMin(e.target.value)} error={errors.ticket_min_minor} />
        <TextField label="Largest cheque (USD)" inputMode="decimal" placeholder="250,000" value={max} onChange={(e) => setMax(e.target.value)} error={errors.ticket_max_minor} />
        <SelectField label="Risk appetite" options={RISK} placeholder="Choose..." value={risk} onChange={(e) => setRisk(e.target.value)} error={errors.risk_appetite} />
      </div>
      <div className="flex gap-gutter-sm">
        <Button type="submit" className="w-auto" loading={save.isPending} loadingLabel="Saving...">Save preferences</Button>
        <Button type="button" variant="secondary" className="w-auto" onClick={onDone}>Cancel</Button>
      </div>
    </form>
  );
}
