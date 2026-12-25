import { Navigate } from "react-router";
import { useAuthStore } from "@/stores/auth";
import { Loading } from "@/features/startups/components/LoadState";

/** `/onboarding` sends people to the screen for the backend's `next_step`. */
export const STEP_PATH: Record<string, string> = {
  basics: "/onboarding/basics",
  background: "/onboarding/background",
  startup_history: "/onboarding/history",
  preferences: "/onboarding/preferences",
  cv: "/onboarding/background", // optional import lives inside Background
  identity: "/onboarding/identity",
  await_verification: "/onboarding/status",
};

export function OnboardingIndex() {
  const me = useAuthStore((s) => s.me);
  if (!me) return <Loading />;
  const to = me.next_step ? STEP_PATH[me.next_step] : undefined;
  return <Navigate to={to ?? "/onboarding/basics"} replace />;
}
