import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextArea } from "@/features/startups/components/StartupFields";
import { marketMessage } from "../errors";

type Props = { label: string; note: string; button: string; min: number; max: number; required?: boolean; mutation: { mutate: (reason: string) => void; isPending: boolean; error: unknown }; onCancel: () => void };

/** A step that can't be taken back and needs a reason: refund, dispute, an admin's decision. */
export function ReasonForm({ label, note, button, min, max, required = true, mutation, onCancel }: Props) {
  const [reason, setReason] = useState("");
  const text = reason.trim();
  return (
    <form
      className="flex flex-col gap-gutter-sm"
      onSubmit={(e) => {
        e.preventDefault();
        mutation.mutate(text);
      }}
    >
      <p className="max-w-[64ch] text-body-sm text-on-surface-muted">{note}</p>
      <TextArea autoFocus label={`${label} (${required ? `${min} to ${max.toLocaleString("en-US")} characters` : "optional"})`} maxLength={max} value={reason} onChange={(e) => setReason(e.target.value)} />
      {mutation.error ? <Alert>{marketMessage(mutation.error)}</Alert> : null}
      <div className="flex flex-wrap gap-gutter-sm">
        <Button type="submit" className="w-auto" disabled={(required || text.length > 0) && text.length < min} loading={mutation.isPending} loadingLabel="Sending...">{button}</Button>
        <Button variant="secondary" className="w-auto" disabled={mutation.isPending} onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}
