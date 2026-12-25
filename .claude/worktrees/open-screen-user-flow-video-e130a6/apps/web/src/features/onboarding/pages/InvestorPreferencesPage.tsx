import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router";
import { TextField } from "@/components/ui/TextField";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { SelectField } from "@/features/startups/components/StartupFields";
import { minorToInput, parseUsdToMinor } from "@/features/startups/money";
import { Chips, StepFrame, SubmitRow } from "../components/Bits";
import { INDUSTRIES, INDUSTRY_LABEL, RISK, STAGES, STAGE_LABEL } from "../constants";
import { fieldErrorsOf, onboardingMessage } from "../errors";
import { useProfile, useSaveStep } from "../hooks";
import type { ProfileValues } from "../types";

export function InvestorPreferencesPage() {
  const q = useProfile();
  if (q.isPending) return <Loading label="Loading your profile..." />;
  if (q.isError) return <LoadError error={q.error} onRetry={() => q.refetch()} what="Your profile" />;
  return <PrefsForm initial={q.data.profile} />;
}

function PrefsForm({ initial }: { initial: ProfileValues }) {
  const navigate = useNavigate();
  const save = useSaveStep();
  const [industries, setIndustries] = useState<string[]>(initial.industries ?? []);
  const [stages, setStages] = useState<string[]>(initial.stages ?? []);
  const [min, setMin] = useState(initial.ticket_min_minor ? minorToInput(initial.ticket_min_minor) : "");
  const [max, setMax] = useState(initial.ticket_max_minor ? minorToInput(initial.ticket_max_minor) : "");
  const [risk, setRisk] = useState(initial.risk_appetite ?? "");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setError(null);
    const local: Record<string, string> = {};
    const lo = parseUsdToMinor(min);
    const hi = parseUsdToMinor(max);
    if (industries.length === 0) local.industries = "Choose between 1 and 10 industries.";
    if (stages.length === 0) local.stages = "Choose at least one stage.";
    if (lo === null) local.ticket_min_minor = "Enter an amount in USD, for example 25,000.";
    if (hi === null) local.ticket_max_minor = "Enter an amount in USD, for example 250,000.";
    if (lo !== null && hi !== null && hi < lo) local.ticket_max_minor = "Maximum must be at least the minimum.";
    if (!risk) local.risk_appetite = "Choose your risk appetite.";
    if (Object.keys(local).length) return setErrors(local);
    try {
      await save.mutateAsync({ key: "preferences", values: { industries, stages, ticket_min_minor: lo, ticket_max_minor: hi, currency: "USD", risk_appetite: risk } });
      navigate("/onboarding", { replace: true });
    } catch (err) {
      setErrors(fieldErrorsOf(err));
      setError(onboardingMessage(err));
    }
  }

  return (
    <StepFrame title="Investment preferences" intro="We use these to suggest startups that fit. Amounts are in US dollars. You can change them later." error={error}>
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-5 sm:gap-6">
        <Chips label="Industries" options={INDUSTRIES.map((i) => [i, INDUSTRY_LABEL[i]!])} value={industries} onChange={setIndustries} error={errors.industries} max={10} />
        <Chips label="Stages" options={STAGES.map((s) => [s, STAGE_LABEL[s]!])} value={stages} onChange={setStages} error={errors.stages} />
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <TextField label="Smallest cheque (USD)" inputMode="decimal" placeholder="25,000" value={min} onChange={(e) => setMin(e.target.value)} error={errors.ticket_min_minor} />
          <TextField label="Largest cheque (USD)" inputMode="decimal" placeholder="250,000" value={max} onChange={(e) => setMax(e.target.value)} error={errors.ticket_max_minor} />
        </div>
        <SelectField label="Risk appetite" placeholder="Choose" options={RISK} value={risk} onChange={(e) => setRisk(e.target.value)} error={errors.risk_appetite} />
        <SubmitRow label="Save and continue" busy={save.isPending} />
      </form>
    </StepFrame>
  );
}
