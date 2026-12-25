import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { applyFieldErrors } from "@/features/auth/errors";
import { minorToInput, normalizePct, parseUsdToMinor } from "../money";
import { startupMessage } from "../errors";
import { useEditStep } from "../hooks";
import type { PitchAnswer, StepKey } from "../types";
import { TextArea } from "./StartupFields";

/** Edit a completed step. Funding and equity are structured; every other step is free text that the AI re-extracts. */
export function StepEditor({ startupId, stepKey, answer, onDone }: { startupId: string; stepKey: StepKey; answer: PitchAnswer | undefined; onDone: () => void }) {
  const edit = useEditStep(startupId);
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<string | null>(null);
  const s = answer?.structured ?? {};
  const [text, setText] = useState(answer?.text ?? "");
  const [amount, setAmount] = useState(typeof s.amount_minor === "number" ? minorToInput(s.amount_minor) : "");
  const [pct, setPct] = useState(typeof s.equity_pct === "string" ? s.equity_pct : "");

  async function save() {
    setError(null);
    setFieldError(null);
    let body: { text: string } | { structured: Record<string, unknown> };
    if (stepKey === "funding_ask") {
      const minor = parseUsdToMinor(amount);
      if (minor === null) return setFieldError("Enter a USD amount such as 750000 or 750,000.00.");
      body = { structured: { amount_minor: minor, currency: "USD", use_of_funds: s.use_of_funds ?? [], gaps: [] } };
    } else if (stepKey === "equity_offered") {
      const n = normalizePct(pct);
      if (!n) return setFieldError("Enter a percentage above 0 and up to 100, for example 10 or 12.5.");
      body = { structured: { equity_pct: n, ...(typeof s.instrument_note === "string" ? { instrument_note: s.instrument_note } : {}), gaps: [] } };
    } else {
      if (!text.trim()) return setFieldError("Write your answer.");
      body = { text: text.trim() };
    }
    try {
      await edit.mutateAsync({ key: stepKey, body });
      onDone();
    } catch (e) {
      if (!applyFieldErrors(e, (_n, err) => setFieldError(err.message ?? "Invalid value."))) setError(startupMessage(e));
    }
  }

  return (
    <div className="flex flex-col gap-gutter-sm rounded border border-outline-variant bg-surface p-gutter-md">
      {error && <Alert>{error}</Alert>}
      {stepKey === "funding_ask" ? (
        <TextField label="Amount to raise (USD)" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} error={fieldError ?? undefined} />
      ) : stepKey === "equity_offered" ? (
        <TextField label="Equity offered (%)" inputMode="decimal" value={pct} onChange={(e) => setPct(e.target.value)} error={fieldError ?? undefined} />
      ) : (
        <TextArea label="Your answer" rows={5} value={text} onChange={(e) => setText(e.target.value)} error={fieldError ?? undefined} />
      )}
      <div className="flex gap-gutter-sm">
        <Button type="button" className="w-auto" loading={edit.isPending} loadingLabel="Saving..." onClick={save}>
          Save change
        </Button>
        <Button type="button" variant="secondary" className="w-auto" onClick={onDone}>
          Cancel
        </Button>
      </div>
      <p className="text-body-sm text-on-surface-muted">Saving changes your pitch, so documents generated earlier will be marked out of date.</p>
    </div>
  );
}
