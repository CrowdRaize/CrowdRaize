import { zodResolver } from "@hookform/resolvers/zod";
import { Bot, Landmark, Mail, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { AuthCard, AuthShell } from "@/components/ui/AuthShell";
import { Button } from "@/components/ui/Button";
import { PasswordField } from "@/components/ui/PasswordField";
import { PasswordStrength } from "@/components/ui/PasswordStrength";
import { TextField } from "@/components/ui/TextField";
import { register as registerAccount } from "../api";
import { SocialButtons } from "../components/SocialButtons";
import { applyFieldErrors, authMessage } from "../errors";
import { type RegisterValues, registerSchema } from "../schemas";

export function SignUpPage() {
  const navigate = useNavigate();
  const [formError, setFormError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    setError,
    watch,
    formState: { errors, isSubmitting },
  } = useForm<RegisterValues>({
    resolver: zodResolver(registerSchema),
    defaultValues: { full_name: "", email: "", password: "", confirm: "", terms: false },
  });
  const password = watch("password") ?? "";

  const onSubmit = handleSubmit(
    async ({ full_name, email, password }) => {
      setFormError(null);
      try {
        await registerAccount({ full_name, email, password });
        // The backend answers 202 for new and existing emails alike; the next step is the same either way.
        navigate(`/verify-email?email=${encodeURIComponent(email)}&sent=1`, { replace: true });
      } catch (e) {
        if (!applyFieldErrors(e, setError)) setFormError(authMessage(e));
      }
    },
    () => setFormError("Please review the highlighted fields before continuing."),
  );

  return (
    <AuthShell
      intro="Raise capital, negotiate terms, and manage Held Payments in one regulated workspace."
      points={[
        { icon: Bot, title: "AI pitch and negotiation intelligence", text: "Benchmark valuation caps, dilution models, and investor readiness before going live." },
        { icon: Landmark, title: "Held Payment with milestone releases", text: "Committed capital is held securely and released only when verified milestones are met." },
        { icon: ShieldCheck, title: "Digital signatures with audit trail", text: "Contracts are signed through an external e-sign handoff with a full compliance record." },
      ]}
    >
      <AuthCard
        badge="Step 1 of 3"
        title="Create your account"
        description="You will verify your email, then choose your role: Founder, Investor, or AI Engineer."
        footer={
          <>
            <span className="text-on-surface-muted">Already have an account?</span>
            <Link to="/login" className="font-label text-label-lg text-primary hover:underline">
              Sign in
            </Link>
          </>
        }
      >
        <SocialButtons />
        {formError && <Alert>{formError}</Alert>}
        <form onSubmit={onSubmit} noValidate className="flex flex-col gap-gutter-md">
          <TextField label="Full legal name" autoComplete="name" placeholder="Elena Rostova" error={errors.full_name?.message} {...register("full_name")} />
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
          <div className="flex flex-col gap-gutter-xs">
            <PasswordField label="Password" autoComplete="new-password" placeholder="Minimum 12 characters" error={errors.password?.message} {...register("password")} />
            <PasswordStrength value={password} />
          </div>
          <PasswordField label="Confirm password" autoComplete="new-password" placeholder="Re-enter password" error={errors.confirm?.message} {...register("confirm")} />

          <div className="flex flex-col gap-1 pt-1">
            <label className="flex cursor-pointer items-start gap-gutter-sm">
              <input type="checkbox" className="mt-0.5 h-4 w-4 rounded border-outline-variant text-primary" {...register("terms")} />
              <span className="text-body-sm text-on-surface-muted">
                I agree to the CrowdRaise <a href="#terms" className="font-medium text-primary hover:underline">Terms of Service</a>,{" "}
                <a href="#privacy" className="font-medium text-primary hover:underline">Privacy Policy</a>, and{" "}
                <a href="#ach" className="font-medium text-primary hover:underline">Held Payment Disclosure</a>.
              </span>
            </label>
            {errors.terms && <p className="text-body-sm text-error">{errors.terms.message}</p>}
          </div>

          <Button type="submit" loading={isSubmitting} loadingLabel="Creating account..." className="mt-1">
            Create CrowdRaise account
          </Button>
        </form>
      </AuthCard>
    </AuthShell>
  );
}
