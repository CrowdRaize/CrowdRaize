import { zodResolver } from "@hookform/resolvers/zod";
import { CheckCircle2 } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useSearchParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { AuthCard, AuthShell } from "@/components/ui/AuthShell";
import { Button } from "@/components/ui/Button";
import { PasswordField } from "@/components/ui/PasswordField";
import { PasswordStrength } from "@/components/ui/PasswordStrength";
import { ApiError } from "@/lib/api";
import { confirmPasswordReset } from "../api";
import { applyFieldErrors, authMessage } from "../errors";
import { type ResetValues, resetSchema } from "../schemas";

export function ResetPasswordPage() {
  const [params] = useSearchParams();
  const token = params.get("token");
  const [done, setDone] = useState<string | null>(null);
  const [linkBad, setLinkBad] = useState(!token);
  const [formError, setFormError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    setError,
    watch,
    formState: { errors, isSubmitting },
  } = useForm<ResetValues>({ resolver: zodResolver(resetSchema), defaultValues: { new_password: "", confirm: "" } });

  const onSubmit = handleSubmit(async ({ new_password }) => {
    if (!token) return;
    setFormError(null);
    try {
      const r = await confirmPasswordReset({ token, new_password });
      setDone(r.message);
    } catch (e) {
      if (e instanceof ApiError && e.code === "token_invalid") setLinkBad(true);
      else if (!applyFieldErrors(e, setError)) setFormError(authMessage(e));
    }
  });

  return (
    <AuthShell headline="Choose a new password." intro="Pick a password you have not used elsewhere. After the change you sign in again on every device.">
      {done ? (
        <AuthCard title="Password changed" description={done}>
          <Alert tone="success">
            <span className="inline-flex items-center gap-1.5">
              <CheckCircle2 className="h-4 w-4" aria-hidden="true" /> Your old password no longer works.
            </span>
          </Alert>
          <Link to="/login" className="inline-flex min-h-[44px] w-full items-center justify-center rounded bg-primary px-gutter-lg py-gutter-sm font-label text-label-lg text-on-primary hover:bg-primary-hover">
            Continue to sign in
          </Link>
        </AuthCard>
      ) : linkBad ? (
        <AuthCard title="This reset link did not work">
          <Alert title="Link invalid or expired">Reset links work once and expire after one hour. Request a new one to continue.</Alert>
          <Link to="/forgot-password" className="inline-flex min-h-[44px] w-full items-center justify-center rounded bg-primary px-gutter-lg py-gutter-sm font-label text-label-lg text-on-primary hover:bg-primary-hover">
            Request a new reset link
          </Link>
        </AuthCard>
      ) : (
        <AuthCard title="Set a new password" description="Use 12 to 128 characters. Common passwords are rejected.">
          {formError && <Alert>{formError}</Alert>}
          <form onSubmit={onSubmit} noValidate className="flex flex-col gap-gutter-md">
            <div className="flex flex-col gap-gutter-xs">
              <PasswordField label="New password" autoComplete="new-password" error={errors.new_password?.message} {...register("new_password")} />
              <PasswordStrength value={watch("new_password") ?? ""} />
            </div>
            <PasswordField label="Confirm new password" autoComplete="new-password" error={errors.confirm?.message} {...register("confirm")} />
            <Button type="submit" loading={isSubmitting} loadingLabel="Saving...">
              Save new password
            </Button>
          </form>
        </AuthCard>
      )}
    </AuthShell>
  );
}
