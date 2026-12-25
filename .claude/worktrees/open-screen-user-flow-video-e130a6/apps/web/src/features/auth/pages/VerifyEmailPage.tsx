import { CheckCircle2, Loader2, MailOpen } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { AuthCard, AuthShell } from "@/components/ui/AuthShell";
import { ApiError } from "@/lib/api";
import { ResendVerification } from "../components/ResendVerification";
import { verifyEmail } from "../api";
import { authMessage } from "../errors";

type State = { status: "verifying" } | { status: "verified" } | { status: "failed"; message: string };

// A verification token works once. React StrictMode mounts effects twice in development, so the request is shared per
// token; otherwise the second call would fail with `token_invalid` and hide the success.
const inFlight = new Map<string, ReturnType<typeof verifyEmail>>();
function verifyOnce(token: string) {
  let p = inFlight.get(token);
  if (!p) {
    p = verifyEmail(token);
    inFlight.set(token, p);
  }
  return p;
}

export function VerifyEmailPage() {
  const [params] = useSearchParams();
  const token = params.get("token");
  const email = params.get("email") ?? "";
  const justSent = params.get("sent") === "1";
  const [state, setState] = useState<State>({ status: "verifying" });

  useEffect(() => {
    if (!token) return;
    let live = true;
    verifyOnce(token)
      .then(() => live && setState({ status: "verified" }))
      .catch((e: unknown) => live && setState({ status: "failed", message: e instanceof ApiError && e.code === "token_invalid" ? "This verification link is invalid, already used, or has expired." : authMessage(e) }));
    return () => {
      live = false;
    };
  }, [token]);

  return (
    <AuthShell
      headline="One step to confirm it is you."
      intro="We verify every email address before an account can be used, so deal and payment notices reach the right person."
    >
      {token ? (
        state.status === "verifying" ? (
          <AuthCard badge="Step 2 of 3" title="Verifying your email">
            <p role="status" className="flex items-center gap-gutter-sm text-body-md text-on-surface-muted">
              <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" /> Verifying account...
            </p>
          </AuthCard>
        ) : state.status === "verified" ? (
          <AuthCard badge="Step 2 of 3" title="Email verified" description="Your email address is confirmed. Sign in to choose your role and continue setup.">
            <Alert tone="success" title="Verification complete">
              <span className="inline-flex items-center gap-1.5">
                <CheckCircle2 className="h-4 w-4" aria-hidden="true" /> You can sign in now.
              </span>
            </Alert>
            <Link to="/login" className="inline-flex min-h-[44px] w-full items-center justify-center rounded bg-primary px-gutter-lg py-gutter-sm font-label text-label-lg text-on-primary hover:bg-primary-hover">
              Continue to sign in
            </Link>
          </AuthCard>
        ) : (
          <AuthCard badge="Step 2 of 3" title="This link did not work">
            <Alert title="Verification failed">{state.message}</Alert>
            <p className="text-body-md text-on-surface-muted">Enter your email address and we will send a new link.</p>
            <ResendVerification initialEmail={email} />
          </AuthCard>
        )
      ) : (
        <AuthCard
          badge="Step 2 of 3"
          title="Check your inbox"
          description={
            email ? (
              <>
                We sent a verification link to <strong className="font-semibold text-on-surface">{email}</strong>. Open it to confirm your email address.
              </>
            ) : (
              "Open the verification link we emailed you to confirm your email address."
            )
          }
          footer={
            <>
              <span className="text-on-surface-muted">Already verified?</span>
              <Link to="/login" className="font-label text-label-lg text-primary hover:underline">
                Sign in
              </Link>
            </>
          }
        >
          <div className="flex items-center gap-gutter-sm rounded bg-surface-muted p-gutter-md text-body-sm text-on-surface-muted">
            <MailOpen className="h-5 w-5 shrink-0 text-primary" aria-hidden="true" />
            Didn't get it? You can request another link below.
          </div>
          <ResendVerification initialEmail={email} startCooldown={justSent} />
        </AuthCard>
      )}
    </AuthShell>
  );
}
