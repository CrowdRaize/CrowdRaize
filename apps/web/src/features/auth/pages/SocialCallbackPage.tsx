import { type FormEvent, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { AuthCard, AuthShell } from "@/components/ui/AuthShell";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { ApiError } from "@/lib/api";
import { routeForUser, startSession } from "@/lib/session";
import { socialCompleteRole, socialSignIn } from "../api";
import { authMessage, safeNext } from "../errors";
import { PROVIDER_LABEL, type NeedsRole, type SocialProvider, isSocialProvider, needsRole, redirectUriFor, takeFlow } from "../social";

const PROVIDER_ERRORS: Record<string, string> = {
  access_denied: "You cancelled the sign-in. Nothing was changed.",
};

/** Messages for the backend codes this screen can meet; others fall back to the server's own sentence. */
function failureMessage(e: unknown, label: string): string {
  if (e instanceof ApiError) {
    if (e.code === "admin_password_only") return "Admin accounts sign in with a password and an authenticator code.";
    if (e.code === "provider_unavailable" || e.status === 502 || e.status === 503) return `${label} is not responding right now. Try again, or sign in with your email.`;
    if (e.code === "validation_error") return "This sign-in could not be completed. Start again from the sign-in page.";
  }
  return authMessage(e);
}

/**
 * Where Google and LinkedIn send people back (`/auth/callback/:provider`). Exchanges the one-time code through the API.
 * A person who is new gets one confirmation step (name and terms) before the account exists.
 */
export function SocialCallbackPage() {
  const { provider: raw } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const provider = isSocialProvider(raw) ? raw : null;
  const label = provider ? PROVIDER_LABEL[provider] : "Your provider";
  const started = useRef(false); // the code works once; React StrictMode runs effects twice in development
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<NeedsRole | null>(null);
  const next = useRef<string | null>(null);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    if (!provider) {
      setError("This sign-in provider is not supported.");
      return;
    }
    const denied = params.get("error");
    const flow = takeFlow(provider, params.get("state"));
    if (denied) {
      const message = PROVIDER_ERRORS[denied] ?? `${label} did not complete the sign-in. Try again.`;
      if (!flow) {
        setError(message);
        return;
      }
      const returnTo = flow.returnTo === "/register" ? "/register" : "/login";
      const returnNext = returnTo === "/login" ? safeNext(flow.next) : null;
      const destination = returnNext ? `${returnTo}?next=${encodeURIComponent(returnNext)}` : returnTo;
      navigate(destination, { replace: true, state: { socialAuthError: message } });
      return;
    }
    const code = params.get("code");
    if (!code || !flow) {
      setError("This sign-in link is invalid or has expired. Start again from the sign-in page.");
      return;
    }
    next.current = flow.next;
    socialSignIn(provider, { code, code_verifier: flow.verifier, redirect_uri: redirectUriFor(provider), nonce: flow.nonce })
      .then((result) => {
        if (needsRole(result)) {
          setPending(result);
          return;
        }
        const me = startSession(result);
        navigate(safeNext(next.current) ?? routeForUser(me), { replace: true });
      })
      .catch((e) => setError(failureMessage(e, label)));
  }, [provider, params, navigate, label]);

  return (
    <AuthShell headline="Capital infrastructure for high-growth startups." intro="Sign in with the account you already use. You choose your role next.">
      <AuthCard title={pending ? "Create your CrowdRaise account" : "Signing you in"} description={pending ? `${label} confirmed your email address.` : `Finishing your ${label} sign-in.`}>
        {error ? (
          <>
            <Alert>{error}</Alert>
            <Link to="/login" className="font-label text-label-lg text-primary hover:underline">
              Back to sign in
            </Link>
          </>
        ) : pending ? (
          <ConfirmNewAccount pending={pending} provider={provider as SocialProvider} onDone={(path) => navigate(safeNext(next.current) ?? path, { replace: true })} onFail={setError} />
        ) : (
          <p className="text-body-md text-on-surface-muted" role="status">
            One moment...
          </p>
        )}
      </AuthCard>
    </AuthShell>
  );
}

function ConfirmNewAccount({ pending, provider, onDone, onFail }: { pending: NeedsRole; provider: SocialProvider; onDone: (path: string) => void; onFail: (message: string) => void }) {
  const [name, setName] = useState(pending.full_name);
  const [terms, setTerms] = useState(false);
  const [busy, setBusy] = useState(false);
  const [nameError, setNameError] = useState<string | undefined>();

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (name.trim().length < 2) {
      setNameError("Enter your full legal name.");
      return;
    }
    setNameError(undefined);
    setBusy(true);
    try {
      const me = startSession(await socialCompleteRole({ signup_token: pending.signup_token, full_name: name.trim() }));
      onDone(routeForUser(me));
    } catch (e) {
      setBusy(false);
      onFail(failureMessage(e, PROVIDER_LABEL[provider]));
    }
  };

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-gutter-md">
      <p className="text-body-md text-on-surface">
        Signing up as <span className="font-medium">{pending.email}</span>
      </p>
      <TextField label="Full legal name" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} error={nameError} />
      <label className="flex cursor-pointer items-start gap-gutter-sm">
        <input type="checkbox" checked={terms} onChange={(e) => setTerms(e.target.checked)} className="mt-0.5 h-4 w-4 rounded border-outline-variant text-primary" />
        <span className="text-body-sm text-on-surface-muted">
          I agree to the CrowdRaise <a href="#terms" className="font-medium text-primary hover:underline">Terms of Service</a>,{" "}
          <a href="#privacy" className="font-medium text-primary hover:underline">Privacy Policy</a>, and{" "}
          <a href="#ach" className="font-medium text-primary hover:underline">Held Payment Disclosure</a>.
        </span>
      </label>
      <Button type="submit" disabled={!terms} loading={busy} loadingLabel="Creating account...">
        Create account and continue
      </Button>
    </form>
  );
}
