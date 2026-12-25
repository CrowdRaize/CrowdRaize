import { zodResolver } from "@hookform/resolvers/zod";
import { MailCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { resendVerification } from "../api";
import { applyFieldErrors, authMessage } from "../errors";
import { type EmailOnlyValues, emailOnlySchema } from "../schemas";
import { useCooldown } from "../use-cooldown";

/** Asks for a fresh verification link. The server answers the same way for any email, so the copy never confirms one. */
export function ResendVerification({ initialEmail, startCooldown }: { initialEmail: string; startCooldown?: boolean }) {
  const { left, start } = useCooldown();
  const [result, setResult] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<EmailOnlyValues>({ resolver: zodResolver(emailOnlySchema), defaultValues: { email: initialEmail } });

  useEffect(() => {
    if (startCooldown) start(60);
  }, [startCooldown, start]);

  const onSubmit = handleSubmit(async ({ email }) => {
    setResult(null);
    try {
      const r = await resendVerification(email);
      setResult({ tone: "success", text: r.message });
      start(60);
    } catch (e) {
      if (!applyFieldErrors(e, setError)) setResult({ tone: "error", text: authMessage(e) });
    }
  });

  return (
    <form onSubmit={onSubmit} noValidate className="flex flex-col gap-gutter-md">
      {result && <Alert tone={result.tone}>{result.text}</Alert>}
      <TextField label="Email address" type="email" autoComplete="email" error={errors.email?.message} {...register("email")} />
      <Button type="submit" variant="secondary" loading={isSubmitting} loadingLabel="Sending..." disabled={left > 0}>
        {left > 0 ? `Resend available in ${left}s` : "Resend verification email"}
      </Button>
      <p className="flex items-center gap-1.5 text-body-sm text-on-surface-muted">
        <MailCheck className="h-4 w-4" aria-hidden="true" /> Links work for 24 hours. Check your spam folder too.
      </p>
    </form>
  );
}
