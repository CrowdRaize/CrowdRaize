import { Loader2 } from "lucide-react";
import { useEffect } from "react";
import { Navigate, Outlet, useLocation } from "react-router";
import { ForbiddenPage } from "@/features/platform/pages/ErrorPages";
import { bootstrapSession, routeForUser } from "@/lib/session";
import { useAuthStore } from "@/stores/auth";

function Boot() {
  return (
    <div role="status" className="flex min-h-screen items-center justify-center text-on-surface-muted">
      <Loader2 className="mr-2 h-5 w-5 animate-spin" aria-hidden="true" /> Loading CrowdRaise...
    </div>
  );
}

/** Restores the session from the refresh cookie once, then renders children. */
export function SessionGate() {
  const ready = useAuthStore((s) => s.bootstrapped);
  useEffect(() => {
    void bootstrapSession();
  }, []);
  return ready ? <Outlet /> : <Boot />;
}

/** Signed-in users only; others go to /login and come back afterwards. */
export function RequireAuth() {
  const me = useAuthStore((s) => s.me);
  const loc = useLocation();
  if (!me) return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`} replace />;
  return <Outlet />;
}

/** Sign-in and sign-up are for signed-out users; signed-in users go where the backend's `next_step` says. */
export function GuestOnly() {
  const me = useAuthStore((s) => s.me);
  if (me) return <Navigate to={routeForUser(me)} replace />;
  return <Outlet />;
}

/** Only these roles may open the routes below; everyone else sees the 403 page. */
export function RequireRole({ roles }: { roles: string[] }) {
  const me = useAuthStore((s) => s.me);
  if (!me || !roles.includes(me.role)) return <ForbiddenPage />;
  return <Outlet />;
}
