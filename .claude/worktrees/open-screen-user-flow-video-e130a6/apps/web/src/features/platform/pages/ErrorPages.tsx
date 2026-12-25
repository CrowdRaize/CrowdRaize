import { CloudOff, FileQuestion, Lock, ServerCrash, Settings2 } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { Link, isRouteErrorResponse, useNavigate, useRouteError } from "react-router";
import logo from "@/assets/crowdraise-logo.jpeg";
import { Button } from "@/components/ui/Button";
import { ApiError } from "@/lib/api";
import { useAuthStore } from "@/stores/auth";

function ErrorCard({ icon: Icon, code, title, text, requestId, children }: { icon: LucideIcon; code?: string; title: string; text: string; requestId?: string | null; children?: React.ReactNode }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-surface p-gutter-md">
      <section role="alert" className="flex w-full max-w-[460px] flex-col items-center gap-gutter-md rounded-lg border border-outline-variant bg-surface-card p-gutter-xl text-center shadow-card">
        <img src={logo} alt="CrowdRaise" className="h-6 w-auto" />
        <span className="flex h-12 w-12 items-center justify-center rounded-full bg-primary-container text-primary">
          <Icon className="h-6 w-6" aria-hidden="true" />
        </span>
        {code && <p className="font-mono text-mono-md text-on-surface-muted">{code}</p>}
        <h1 className="font-headline text-headline-md text-on-surface">{title}</h1>
        <p className="text-body-md text-on-surface-muted">{text}</p>
        {requestId && <p className="font-mono text-body-sm text-on-surface-muted">Reference: {requestId}</p>}
        <div className="flex w-full flex-col gap-gutter-sm">{children}</div>
      </section>
    </div>
  );
}

function HomeLink() {
  const signedIn = useAuthStore((s) => !!s.me);
  return (
    <Link to={signedIn ? "/app" : "/login"} className="inline-flex min-h-[44px] w-full items-center justify-center rounded bg-primary px-gutter-lg py-gutter-sm font-label text-label-lg text-on-primary hover:bg-primary-hover">
      {signedIn ? "Back to your workspace" : "Go to sign in"}
    </Link>
  );
}

export const NotFoundPage = () => (
  <ErrorCard icon={FileQuestion} code="404" title="Page not found" text="The page you opened does not exist or has moved. Check the address, or go back to your workspace.">
    <HomeLink />
  </ErrorCard>
);

export const ForbiddenPage = () => (
  <ErrorCard icon={Lock} code="403" title="You don't have access to this page" text="Your account type can't open this area. If you think this is a mistake, contact support.">
    <HomeLink />
  </ErrorCard>
);

export const OfflinePage = () => (
  <ErrorCard icon={CloudOff} title="You're offline" text="CrowdRaise can't reach the network. Check your connection; the page works again as soon as you are back online.">
    <Button onClick={() => window.location.reload()}>Reload page</Button>
  </ErrorCard>
);

/** `/config` did not load, so the signed-in app cannot start safely (disclaimer texts and AI state are unknown). */
export const ConfigErrorPage = ({ onRetry }: { onRetry: () => void }) => (
  <ErrorCard icon={Settings2} title="We couldn't load CrowdRaise settings" text="The workspace needs its settings before it can open. This is usually temporary.">
    <Button onClick={onRetry}>Try again</Button>
  </ErrorCard>
);

/** Router error boundary: unexpected render errors and unhandled route errors. Shows the request id when there is one. */
export function CrashPage() {
  const error = useRouteError();
  const navigate = useNavigate();
  if (isRouteErrorResponse(error) && error.status === 404) return <NotFoundPage />;
  const requestId = error instanceof ApiError ? error.requestId : null;
  return (
    <ErrorCard icon={ServerCrash} code="500" title="Something went wrong" text="We hit an unexpected problem. Try again, and if it keeps happening contact support with the reference below." requestId={requestId}>
      <Button onClick={() => window.location.reload()}>Reload page</Button>
      <Button variant="secondary" onClick={() => navigate("/app", { replace: true })}>
        Back to your workspace
      </Button>
    </ErrorCard>
  );
}
