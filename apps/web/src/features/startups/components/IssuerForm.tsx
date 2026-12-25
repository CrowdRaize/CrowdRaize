import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { applyFieldErrors } from "@/features/auth/errors";
import { US_STATES } from "../constants";
import { startupMessage } from "../errors";
import { useSaveIssuer } from "../hooks";
import type { Startup } from "../types";
import { SelectField } from "./StartupFields";

const issuerSchema = z.object({
  legal_entity_name: z.string().trim().min(2, "Use 2 to 120 characters.").max(120, "Use 2 to 120 characters."),
  entity_state: z.string().min(1, "Choose the state of incorporation."),
  ein: z.string().trim().regex(/^\d{2}-?\d{7}$/, "Use the 9-digit EIN, for example 12-3456789.").or(z.literal("")),
});
type IssuerValues = z.infer<typeof issuerSchema>;

/** Optional legal entity / EIN identity card shown at the end of the founder flow before publishing. */
export function IssuerForm({ s }: { s: Startup }) {
  const save = useSaveIssuer(s.id);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const hasEin = !!s.issuer?.ein_last4_set;
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<IssuerValues>({
    resolver: zodResolver(issuerSchema.refine((v) => hasEin || v.ein !== "", { path: ["ein"], message: "Enter your EIN." })),
    defaultValues: {
      legal_entity_name: s.issuer?.legal_entity_name ?? "",
      entity_state: s.issuer?.entity_state ?? "",
      ein: "",
    },
  });

  const onSubmit = handleSubmit(async (v) => {
    setMsg(null);
    try {
      await save.mutateAsync({
        legal_entity_name: v.legal_entity_name,
        entity_state: v.entity_state,
        ...(v.ein ? { ein: v.ein } : {}),
      });
      setMsg({ ok: true, text: "Legal entity details saved." });
    } catch (e) {
      if (!applyFieldErrors(e, setError)) setMsg({ ok: false, text: startupMessage(e) });
    }
  });

  return (
    <section className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
      <div className="flex flex-wrap items-start justify-between gap-gutter-sm">
        <div>
          <h2 className="font-headline text-headline-sm">Legal entity &amp; EIN</h2>
          <p className="text-body-md text-on-surface-muted">
            Optional. You can publish without this and add or update your legal entity details anytime. The EIN is stored encrypted and shown masked.
          </p>
        </div>
        <span className="rounded-full border border-outline-variant bg-surface-muted px-2.5 py-0.5 font-label text-label-sm text-on-surface-muted">
          Optional
        </span>
      </div>
      {msg && <Alert tone={msg.ok ? "success" : "error"}>{msg.text}</Alert>}
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-gutter-md">
        <TextField
          label="Legal entity name"
          placeholder="LedgerMesh AI, Inc."
          error={errors.legal_entity_name?.message}
          {...register("legal_entity_name")}
        />
        <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-2">
          <SelectField
            label="State of incorporation"
            placeholder="Choose state"
            options={US_STATES.map((x) => [x, x])}
            error={errors.entity_state?.message}
            {...register("entity_state")}
          />
          <TextField
            label={hasEin ? `EIN (saved: ${s.issuer?.ein_masked ?? "hidden"}; leave blank to keep)` : "EIN"}
            inputMode="numeric"
            placeholder="12-3456789"
            autoComplete="off"
            error={errors.ein?.message}
            {...register("ein")}
          />
        </div>
        <Button type="submit" variant="secondary" className="w-auto self-start" loading={isSubmitting} loadingLabel="Saving...">
          Save issuer details
        </Button>
      </form>
    </section>
  );
}
