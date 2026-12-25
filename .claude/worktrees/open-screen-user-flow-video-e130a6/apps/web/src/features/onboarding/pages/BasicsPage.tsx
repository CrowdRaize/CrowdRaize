import { type FormEvent, useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { TextField } from "@/components/ui/TextField";
import { SelectField } from "@/features/startups/components/StartupFields";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { countryOptions, US_STATES } from "../constants";
import { fieldErrorsOf, onboardingMessage } from "../errors";
import { useEligibility, useProfile, useSaveStep } from "../hooks";
import { StepFrame, SubmitRow } from "../components/Bits";
import type { ProfileValues } from "../types";

export function BasicsPage() {
  const q = useProfile();
  if (q.isPending) return <Loading label="Loading your profile..." />;
  if (q.isError) return <LoadError error={q.error} onRetry={() => q.refetch()} what="Your profile" />;
  return <BasicsForm initial={q.data.profile} />;
}

function BasicsForm({ initial }: { initial: ProfileValues }) {
  const navigate = useNavigate();
  const save = useSaveStep();
  const elig = useEligibility();
  const countries = useMemo(countryOptions, []);
  const [v, setV] = useState({ full_name: initial.full_name ?? "", country: initial.country ?? "", state: initial.state ?? "", phone: initial.phone ?? "", date_of_birth: initial.date_of_birth ?? "" });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof typeof v) => (e: { target: { value: string } }) => setV((p) => ({ ...p, [k]: e.target.value }));
  const nonUs = v.country !== "" && v.country !== "US";

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setErrors({});
    setError(null);
    const local: Record<string, string> = {};
    if (v.full_name.trim().length < 2) local.full_name = "Enter your full name.";
    if (!v.country) local.country = "Choose your country.";
    if (v.country === "US" && !v.state) local.state = "Choose your state.";
    if (!v.date_of_birth) local.date_of_birth = "Enter your date of birth.";
    if (Object.keys(local).length) return setErrors(local);
    try {
      await save.mutateAsync({ key: "basics", values: { full_name: v.full_name.trim(), country: v.country, state: v.country === "US" ? v.state : "", phone: v.phone.trim() || null, date_of_birth: v.date_of_birth } });
      navigate("/onboarding", { replace: true });
    } catch (err) {
      setErrors(fieldErrorsOf(err));
      setError(onboardingMessage(err));
    }
  }

  return (
    <StepFrame title="Your basics" intro="We use this to confirm who you are and where you can invest or raise. You must be 18 or older." error={error}>
      {nonUs && (
        <Alert tone="warning" title="US residents only for now">
          {elig.data?.message ?? "Investing and fundraising on CrowdRaise are currently available to US residents only."} You can still finish your profile.
        </Alert>
      )}
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-5 sm:gap-6">
        <TextField label="Full legal name" autoComplete="name" value={v.full_name} onChange={set("full_name")} error={errors.full_name} />
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <SelectField label="Country" placeholder="Choose country" options={countries} value={v.country} onChange={set("country")} error={errors.country} />
          {v.country === "US" && <SelectField label="State" placeholder="Choose state" options={US_STATES.map((s) => [s, s])} value={v.state} onChange={set("state")} error={errors.state} />}
        </div>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <TextField label="Date of birth" type="date" autoComplete="bday" value={v.date_of_birth} onChange={set("date_of_birth")} error={errors.date_of_birth} />
          <TextField label="Phone (optional)" type="tel" autoComplete="tel" placeholder="+14155550123" value={v.phone} onChange={set("phone")} error={errors.phone} />
        </div>
        <SubmitRow label="Save and continue" busy={save.isPending} />
      </form>
    </StepFrame>
  );
}
