import { Navigate } from "react-router";
import { AdminDashboardPage } from "@/features/dashboards/pages/AdminDashboard";
import { InvestorDashboardPage } from "@/features/dashboards/pages/InvestorDashboard";
import { FounderDashboardPage } from "@/features/dashboards/pages/FounderDashboard";
import { EngineerHome } from "@/features/marketplace/pages/EngineerHome";
import { routeForUser } from "@/lib/session";
import { useAuthStore } from "@/stores/auth";

/** Workspace home inside the app shell: the dashboard of the role. */
export function HomePage() {
  const me = useAuthStore((s) => s.me);
  if (!me) return <Navigate to="/login" replace />;
  const to = routeForUser(me);
  if (to !== "/app") return <Navigate to={to} replace />;
  if (me.role === "founder") return <FounderDashboardPage />;
  if (me.role === "investor") return <InvestorDashboardPage />;
  if (me.role === "admin") return <AdminDashboardPage />;
  return <EngineerHome />;
}
