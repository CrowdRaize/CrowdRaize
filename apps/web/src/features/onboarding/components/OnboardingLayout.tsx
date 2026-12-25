import { ArrowRight, Check, LogOut } from "lucide-react";
import { Link, Navigate, Outlet, useLocation } from "react-router";
import logo from "@/assets/crowdraise-logo-white.png";
import { ConfigProvider } from "@/features/platform/config-context";
import { useConfig } from "@/features/platform/hooks";
import { ConfigErrorPage } from "@/features/platform/pages/ErrorPages";
import { cn } from "@/lib/cn";
import { signOut } from "@/lib/session";
import { useAuthStore } from "@/stores/auth";
import { STEP_LABEL } from "../constants";
import { useWizardState } from "../hooks";

const PATH: Record<string, string> = { basics: "basics", background: "background", startup_history: "history", preferences: "preferences", identity: "identity" };
const ROLE_LABEL = { founder: "Founder setup", investor: "Investor setup", engineer: "Engineer setup" } as const;

/** Frame for the whole onboarding flow: steps on the left, the current step on the right. */
export function OnboardingLayout() {
  const me = useAuthStore((s) => s.me);
  const config = useConfig();
  const state = useWizardState();
  const loc = useLocation();
  if (!me) return null;
  if (me.status === "active" && loc.pathname !== "/onboarding/status") return <Navigate to="/app" replace />;
  if (me.next_step === "choose_role") return <Navigate to="/choose-role" replace />;
  if (me.next_step === "verify_email") return <Navigate to="/verify-email" replace />;
  if (config.isPending) {
    return (
      <div role="status" className="flex min-h-screen items-center justify-center text-on-surface-muted">
        Loading onboarding...
      </div>
    );
  }
  if (config.isError) return <ConfigErrorPage onRetry={() => config.refetch()} />;

  // CV import lives inside Background.
  const steps = state.data?.steps.filter((step) => step.key !== "cv") ?? [];
  const pct = state.data?.progress_pct ?? 0;
  const roleLabel = me.role === "founder" || me.role === "investor" || me.role === "engineer"
    ? ROLE_LABEL[me.role]
    : "Profile setup";

  return (
    <ConfigProvider value={config.data}>
      <div className="min-h-screen bg-gradient-to-br from-surface via-primary-container to-surface text-on-surface">
        <header className="border-b border-white/10 bg-deep-navy">
          <div className="mx-auto flex min-h-16 max-w-[1200px] items-center justify-between gap-4 px-4 sm:px-6 lg:px-8">
            <img src={logo} alt="CrowdRaise" className="h-8 w-auto" />
            <button type="button" onClick={() => void signOut()} className="inline-flex min-h-11 items-center gap-2 rounded px-3 font-label text-label-lg text-on-navy-muted hover:bg-white/10 hover:text-on-navy focus-visible:outline focus-visible:outline-2 focus-visible:outline-sky-blue">
              <LogOut className="h-4 w-4" aria-hidden="true" />
              Sign out
            </button>
          </div>
        </header>
        <div className="mx-auto grid max-w-[1200px] items-start gap-4 px-4 py-5 sm:gap-6 sm:px-6 sm:py-8 lg:grid-cols-[272px_minmax(0,1fr)] lg:gap-8 lg:px-8 lg:py-10">
          <nav aria-label="Onboarding steps" className="rounded-xl bg-deep-navy p-4 text-on-navy shadow-card sm:p-6 lg:sticky lg:top-8 lg:p-5">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
              <h2 className="font-headline text-headline-sm">{roleLabel}</h2>
              {state.data && <span className="font-label text-label-lg tabular-nums text-on-navy-muted">{pct}% complete</span>}
            </div>
            {state.data && (
              <>
                <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-white/20" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label="Profile progress">
                  <div className="h-full rounded-full bg-sky-blue" style={{ width: `${pct}%` }} />
                </div>
                <ol className="mt-4 grid grid-cols-2 gap-1.5 border-t border-white/15 pt-3 lg:grid-cols-1 lg:gap-1">
                  {steps.map(({ key, status }, index) => {
                    const to = `/onboarding/${PATH[key]}`;
                    const here = loc.pathname === to || (key === "identity" && loc.pathname === "/onboarding/status");
                    const complete = status === "completed";
                    return (
                      <li key={key} className="min-w-0">
                        <Link to={to} aria-current={here ? "step" : undefined} className={cn("flex min-h-12 items-center gap-2 rounded-md border px-2 py-1.5 font-label text-label-lg focus-visible:outline focus-visible:outline-2 focus-visible:outline-sky-blue sm:gap-3 sm:px-3", here ? "border-sky-blue/50 bg-white/15 text-on-navy" : "border-transparent text-on-navy-muted hover:bg-white/10 hover:text-on-navy")}>
                          <span className={cn("flex h-7 w-7 shrink-0 items-center justify-center rounded-full font-label text-label-md tabular-nums", here ? "bg-sky-blue text-deep-navy" : "bg-white/10 text-on-navy")}>
                            {complete ? <><Check className="h-4 w-4" aria-hidden="true" /><span className="sr-only">Completed</span></> : <span aria-hidden="true">{index + 1}</span>}
                          </span>
                          <span className="flex-1">{STEP_LABEL[key]}</span>
                          {here && <ArrowRight className="hidden h-4 w-4 shrink-0 lg:block" aria-hidden="true" />}
                        </Link>
                      </li>
                    );
                  })}
                </ol>
              </>
            )}
          </nav>
          <main className="min-w-0">
            <Outlet />
          </main>
        </div>
      </div>
    </ConfigProvider>
  );
}
