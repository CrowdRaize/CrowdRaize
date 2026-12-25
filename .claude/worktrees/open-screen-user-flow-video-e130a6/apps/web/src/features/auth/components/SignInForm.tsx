import { zodResolver } from "@hookform/resolvers/zod";
import { Mail } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate, useSearchParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { PasswordField } from "@/components/ui/PasswordField";
import { TextField } from "@/components/ui/TextField";
import { ApiError } from "@/lib/api";
import { routeForUser, startSession } from "@/lib/session";
import { useAuthStore } from "@/stores/auth";
import { getPublicConfig, isMfaChallenge, login } from "../api";
import { applyFieldErrors, authMessage, safeNext } from "../errors";
import { type LoginValues, loginSchema } from "../schemas";
import { SocialButtons } from "./SocialButtons";

type Banner =
  | { kind: "error"; message: string }
  | { kind: "unverified"; message: string; email: string }
  | { kind: "suspended"; message: string; supportEmail: string | null };

/** Email and password step, shared by `/login` and `/admin/login`. Admins with 2FA continue at `/admin/mfa`. */
export function SignInForm({ admin = false }: { admin?: boolean }) {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [banner, setBanner] = useState<Banner | null>(
    params.get("state") === "suspended" ? { kind: "suspended", message: "This account is suspended.", supportEmail: null } : null,
  );
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<LoginValues>({ resolver: zodResolver(loginSchema), defaultValues: { email: params.get("email") ?? "", password: "" } });

  const onSubmit = handleSubmit(async (values) => {
    setBanner(null);
    try {
      const result = await login(values);
      if (isMfaChallenge(result)) {
        useAuthStore.getState().setMfa({ mfaToken: result.mfa_token, email: values.email, expiresAt: Date.now() + result.expires_in * 1000 });
        navigate("/admin/mfa", { replace: true });
        return;
      }
      const me = startSession(result);
      navigate(safeNext(params.get("next")) ?? routeForUser(me), { replace: true });
    } catch (e) {
      if (applyFieldErrors(e, setError)) return;
      if (e instanceof ApiError && e.code === "email_unverified") {
        setBanner({ kind: "unverified", message: e.message, email: values.email });
      } else if (e instanceof ApiError && e.code === "account_suspended") {
        // The design shows restricted accounts as an inline banner with the support path, not a separate screen.
        const supportEmail = await getPublicConfig().then((c) => c.support_email).catch(() => null);
        setBanner({ kind: "suspended", message: e.message, supportEmail });
      } else {
        setBanner({ kind: "error", message: authMessage(e) });
      }
    }
  });

  return (
    <>
      {!admin && <SocialButtons next={safeNext(params.get("next"))} />}
    <form onSubmit={onSubmit} noValidate className="flex flex-col gap-gutter-md">
      {banner?.kind === "error" && <Alert>{banner.message}</Alert>}
      {banner?.kind === "unverified" && (
        <Alert tone="warning" title="Verify your email to sign in">
          {banner.message}{" "}
          <Link to={`/verify-email?email=${encodeURIComponent(banner.email)}`} className="font-label text-label-lg underline">
            Resend verification email
          </Link>
        </Alert>
      )}
      {banner?.kind === "suspended" && (
        <Alert title="Restricted account">
          {banner.message} Sign-in is on hold while the account is under review.{" "}
          {banner.supportEmail ? (
            <>
              Contact{" "}
              <a href={`mailto:${banner.supportEmail}`} className="font-label text-label-lg underline">
                {banner.supportEmail}
              </a>{" "}
              to open a support ticket.
            </>
          ) : (
            "Contact CrowdRaise support to open a ticket."
          )}
        </Alert>
      )}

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
      <PasswordField label="Password" autoComplete="current-password" error={errors.password?.message} {...register("password")} />

      {!admin && (
        <div className="-mt-gutter-xs flex justify-end">
          <Link to="/forgot-password" className="font-label text-label-md text-primary hover:underline">
            Forgot password?
          </Link>
        </div>
      )}

      <Button type="submit" loading={isSubmitting} loadingLabel="Signing in...">
        {admin ? "Continue to verification" : "Sign in to workspace"}
      </Button>
    </form>
    </>
  );
}
