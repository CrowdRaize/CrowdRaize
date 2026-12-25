import { Navigate } from "react-router";
import { ROLE_LABEL } from "@/app/nav";
import { AdminDashboardPage } from "@/features/dashboards/pages/AdminDashboard";
import { InvestorDashboardPage } from "@/features/dashboards/pages/InvestorDashboard";
import { FounderDashboardPage } from "@/features/dashboards/pages/FounderDashboard";
import { routeForUser } from "@/lib/session";
import { useAuthStore } from "@/stores/auth";

/** Workspace home inside the app shell: the founder dashboard for founders; other roles get a placeholder until their dashboards are built. */
export function HomePage() {
  const me = useAuthStore((s) => s.me);
  if (!me) return <Navigate to="/login" replace />;
  const to = routeForUser(me);
  if (to !== "/app") return <Navigate to={to} replace />;
  if (me.role === "founder") return <FounderDashboardPage />;
  if (me.role === "investor") return <InvestorDashboardPage />;
  if (me.role === "admin") return <AdminDashboardPage />;
  return (
    <section className="flex max-w-[560px] flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-xl shadow-card">
      <h1 className="font-headline text-headline-md">Welcome, {me.full_name}</h1>
      <dl className="grid grid-cols-[auto_1fr] gap-x-gutter-md gap-y-1 text-body-md">
        <dt className="text-on-surface-muted">Email</dt>
        <dd>{me.email}</dd>
        <dt className="text-on-surface-muted">Role</dt>
        <dd>{ROLE_LABEL[me.role]}</dd>
        <dt className="text-on-surface-muted">Status</dt>
        <dd>{me.status.replace(/_/g, " ")}</dd>
        {me.next_step && (
          <>
            <dt className="text-on-surface-muted">Next step</dt>
            <dd className="font-mono text-mono-md">{me.next_step}</dd>
          </>
        )}
      </dl>
      <p className="text-body-sm text-on-surface-muted">Dashboards are built in a later module.</p>
    </section>
  );
}
