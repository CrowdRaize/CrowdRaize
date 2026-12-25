import { zodResolver } from "@hookform/resolvers/zod";
import { Mail, MailCheck } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { AuthCard, AuthShell } from "@/components/ui/AuthShell";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { requestPasswordReset } from "../api";
import { applyFieldErrors, authMessage } from "../errors";
import { type EmailOnlyValues, emailOnlySchema } from "../schemas";
import { useCooldown } from "../use-cooldown";

export function ForgotPasswordPage() {
  const [sent, setSent] = useState<{ email: string; message: string } | null>(null);
  const [error, setError_] = useState<string | null>(null);
  const { left, start } = useCooldown();
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<EmailOnlyValues>({ resolver: zodResolver(emailOnlySchema), defaultValues: { email: "" } });

  const send = async (email: string) => {
    setError_(null);
    try {
      const r = await requestPasswordReset(email);
      setSent({ email, message: r.message });
      start(60);
    } catch (e) {
      if (!applyFieldErrors(e, setError)) setError_(authMessage(e));
    }
  };

  return (
    <AuthShell headline="Reset your password securely." intro="Enter the email address on your account. If it matches, we send a one-time link that works for one hour.">
      {sent ? (
        <AuthCard
          title="Check your email"
          description={
            <>
              {sent.message} Sent to <strong className="font-semibold text-on-surface">{sent.email}</strong>.
            </>
          }
          footer={
            <Link to="/login" className="font-label text-label-lg text-primary hover:underline">
              Back to sign in
            </Link>
          }
        >
          {error && <Alert>{error}</Alert>}
          <div className="flex items-center gap-gutter-sm rounded bg-surface-muted p-gutter-md text-body-sm text-on-surface-muted">
            <MailCheck className="h-5 w-5 shrink-0 text-primary" aria-hidden="true" /> The link can be used once. If you did not ask for it, ignore the email.
          </div>
          <Button variant="secondary" disabled={left > 0} onClick={() => send(sent.email)}>
            {left > 0 ? `Send again in ${left}s` : "Send reset instructions again"}
          </Button>
        </AuthCard>
      ) : (
        <AuthCard
          title="Forgot your password?"
          description="We will email reset instructions if an account exists for this address."
          footer={
            <Link to="/login" className="font-label text-label-lg text-primary hover:underline">
              Back to sign in
            </Link>
          }
        >
          {error && <Alert>{error}</Alert>}
          <form onSubmit={handleSubmit(({ email }) => send(email))} noValidate className="flex flex-col gap-gutter-md">
            <TextField
              label="Work email"
              type="email"
              autoComplete="email"
              inputMode="email"
              placeholder="elena@company.com"
              icon={<Mail className="h-[18px] w-[18px]" aria-hidden="true" />}
              error={errors.email?.message}
              {...register("email")}
            />
            <Button type="submit" loading={isSubmitting} loadingLabel="Sending...">
              Send reset instructions
            </Button>
          </form>
        </AuthCard>
      )}
    </AuthShell>
  );
}
