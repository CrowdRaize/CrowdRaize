import { ArrowRight, Bot, CheckCircle2, Circle, FileCheck2, Landmark, Rocket, ShieldCheck, ShieldHalf } from "lucide-react";
import { useState } from "react";
import { Navigate, useNavigate } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { AuthCard, AuthShell } from "@/components/ui/AuthShell";
import { Button } from "@/components/ui/Button";
import { ApiError } from "@/lib/api";
import { cn } from "@/lib/cn";
import { reloadMe, routeForUser } from "@/lib/session";
import { useAuthStore } from "@/stores/auth";
import { chooseRole } from "../api";
import { authMessage } from "../errors";

type RoleKey = "founder" | "investor" | "engineer";

// Public registration offers these three only. Admin accounts are provisioned internally and never appear here.
const ROLES: { key: RoleKey; label: string; text: string; icon: typeof Rocket; tile: string }[] = [
  { key: "founder", label: "Founder", text: "Build and publish startup pitches, connect with investors and manage fundraising.", icon: Rocket, tile: "bg-primary text-on-primary" },
  { key: "investor", label: "Investor", text: "Discover startups, evaluate opportunities and negotiate investment terms.", icon: Landmark, tile: "bg-deep-navy text-on-navy" },
  { key: "engineer", label: "Engineer", text: "Publish and sell AI agents through the marketplace.", icon: Bot, tile: "bg-tertiary text-on-tertiary" },
];

export function ChooseRolePage() {
  const navigate = useNavigate();
  const me = useAuthStore((s) => s.me);
  const [role, setRole] = useState<RoleKey>("founder");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Already chose a role (or has another step to do first): follow the backend's `next_step`.
  if (me && me.next_step !== "choose_role") return <Navigate to={routeForUser(me)} replace />;

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await chooseRole(role);
    } catch (e) {
      // 409 role_already_chosen means another tab or an earlier attempt succeeded; carry on with fresh state.
      if (!(e instanceof ApiError && e.code === "role_already_chosen")) {
        setError(authMessage(e));
        setBusy(false);
        return;
      }
    }
    try {
      navigate(routeForUser(await reloadMe()), { replace: true });
    } catch (e) {
      setError(authMessage(e));
      setBusy(false);
    }
  };

  const label = ROLES.find((r) => r.key === role)?.label;

  return (
    <AuthShell
      headline="Tailored workspaces for every participant."
      intro="Select your primary role to configure compliance checks, onboarding workflows, and workspace permissions."
      points={[
        { icon: ShieldHalf, title: "Role-isolated permissions", text: "Founders, accredited investors, and AI engineers operate in dedicated environments." },
        { icon: FileCheck2, title: "Verification matched to your role", text: "Your role determines the exact verification documents requested after sign-up." },
        { icon: ShieldCheck, title: "Chosen once", text: "Your role is set once during setup. Contact support to change it later." },
      ]}
      width="max-w-[560px]"
    >
      <AuthCard badge="Step 3 of 3" title="Choose your CrowdRaise role" description="Select the workspace that matches how you participate.">
        {error && <Alert>{error}</Alert>}
        <div role="radiogroup" aria-label="Workspace role" className="flex flex-col gap-gutter-md">
          {ROLES.map(({ key, label: name, text, icon: Icon, tile }) => {
            const on = key === role;
            return (
              <button
                key={key}
                type="button"
                role="radio"
                aria-checked={on}
                onClick={() => setRole(key)}
                className={cn(
                  "flex w-full items-start gap-gutter-md rounded-md p-gutter-lg text-left transition-colors duration-state-change",
                  on ? "border-2 border-primary bg-primary-container/25" : "border border-outline-variant bg-surface-card hover:border-electric-blue hover:bg-surface-muted",
                )}
              >
                <span className={cn("flex h-11 w-11 shrink-0 items-center justify-center rounded", tile)}>
                  <Icon className="h-[22px] w-[22px]" aria-hidden="true" />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex items-center justify-between gap-gutter-sm">
                    <span className="font-headline text-headline-sm text-on-surface">{name}</span>
                    {on ? <CheckCircle2 className="h-5 w-5 text-primary" aria-hidden="true" /> : <Circle className="h-5 w-5 text-outline-variant" aria-hidden="true" />}
                  </span>
                  <span className="mt-1 block text-body-md text-on-surface-muted">{text}</span>
                </span>
              </button>
            );
          })}
        </div>
        <p className="rounded border border-outline-variant bg-surface-muted p-gutter-md text-body-sm text-on-surface-muted">
          Enterprise Admin accounts are provisioned internally by CrowdRaise Compliance and are not available through public registration.
        </p>
        <Button onClick={submit} loading={busy} loadingLabel="Saving your role...">
          <span className="inline-flex items-center gap-gutter-sm">
            Continue as {label} <ArrowRight className="h-[18px] w-[18px]" aria-hidden="true" />
          </span>
        </Button>
      </AuthCard>
    </AuthShell>
  );
}
