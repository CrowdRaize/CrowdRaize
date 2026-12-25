import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, Navigate, useNavigate } from "react-router";
import logo from "@/assets/crowdraise-logo.jpeg";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { ApiError } from "@/lib/api";
import { startSession } from "@/lib/session";
import { useAuthStore } from "@/stores/auth";
import { loginMfa } from "../api";
import { applyFieldErrors, authMessage } from "../errors";
import { type MfaValues, mfaSchema } from "../schemas";

/** Admin MFA gate: the second step of an admin sign-in. The challenge lives in memory only and lasts five minutes. */
export function AdminMfaPage() {
  const navigate = useNavigate();
  const mfa = useAuthStore((s) => s.mfa);
  const [error, setFormError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<MfaValues>({ resolver: zodResolver(mfaSchema), defaultValues: { code: "" } });

  if (!mfa) return <Navigate to="/admin/login" replace />;

  const onSubmit = handleSubmit(async ({ code }) => {
    setFormError(null);
    try {
      const result = await loginMfa({ mfa_token: mfa.mfaToken, code: code.trim() });
      startSession(result);
      navigate("/app", { replace: true });
    } catch (e) {
      if (e instanceof ApiError && e.code === "mfa_token_invalid") {
        useAuthStore.getState().setMfa(null);
        navigate("/admin/login", { replace: true });
        return;
      }
      if (!applyFieldErrors(e, setError)) setFormError(authMessage(e));
    }
  });

  return (
    <div className="flex min-h-screen items-center justify-center bg-surface p-gutter-md">
      <section className="flex w-full max-w-[460px] flex-col gap-gutter-lg rounded-lg border border-outline-variant bg-surface-card p-gutter-lg shadow-card sm:p-gutter-xl">
        <div className="flex items-center justify-between">
          <img src={logo} alt="CrowdRaise" className="h-6 w-auto object-contain" />
          <span className="rounded-full bg-secondary-container px-2.5 py-0.5 font-label text-label-sm text-on-secondary-container">Internal admin only</span>
        </div>
        <div>
          <h1 className="font-headline text-headline-md text-on-surface">Admin MFA verification</h1>
          <p className="mt-1 text-body-md text-on-surface-muted">
            Enter the 6-digit code from your authenticator app for <strong className="font-semibold text-on-surface">{mfa.email}</strong> to open CrowdRaise Operations.
          </p>
        </div>
        {error && <Alert>{error}</Alert>}
        <form onSubmit={onSubmit} noValidate className="flex flex-col gap-gutter-lg">
          <TextField
            label="6-digit authenticator code"
            mono
            inputMode="text"
            autoComplete="one-time-code"
            autoFocus
            placeholder="000000"
            hint="Lost your device? Enter one of your recovery codes instead."
            error={errors.code?.message}
            {...register("code")}
          />
          <Button type="submit" loading={isSubmitting} loadingLabel="Verifying code...">
            Verify 6-digit code
          </Button>
        </form>
        <Link to="/admin/login" onClick={() => useAuthStore.getState().setMfa(null)} className="text-center font-label text-label-md text-primary hover:underline">
          Start over
        </Link>
      </section>
    </div>
  );
}
