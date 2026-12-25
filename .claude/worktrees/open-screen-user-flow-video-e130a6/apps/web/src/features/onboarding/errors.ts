import { ApiError } from "@/lib/api";

/** One sentence for a failed onboarding call. Per-field problems are shown on the fields, not here. */
export function onboardingMessage(e: unknown): string {
  if (e instanceof Error && !(e instanceof ApiError)) return e.message;
  if (!(e instanceof ApiError)) return "Something went wrong. Try again.";
  switch (e.code) {
    case "network_error":
      return e.message;
    case "step_incomplete":
      return "Complete the highlighted fields to continue.";
    case "onboarding_incomplete":
      return "Finish your profile steps before verifying your identity.";
    case "verification_already_open":
      return "You already have a verification in progress.";
    case "already_verified":
      return "Your identity is already verified.";
    case "document_not_ready":
      return "A file is still being scanned. Wait a moment and try again.";
    case "rate_limited":
      return `Too many attempts.${e.retryAfterS ? ` Try again in ${e.retryAfterS} seconds.` : ""}`;
    case "ai_paused":
    case "ai_unavailable":
      return "CV reading is unavailable right now. You can fill the fields in by hand.";
    case "cv_already_applied":
      return "These suggestions were already applied.";
    case "validation_error":
      return Object.keys(e.fieldErrors).length ? "Check the highlighted fields." : e.message;
    default:
      return e.status >= 500 ? "Something went wrong on our side. Try again." : e.message;
  }
}

/** First message per field from a 400 `details.fields` (also `details.missing` from `step_incomplete`). */
export function fieldErrorsOf(e: unknown): Record<string, string> {
  if (!(e instanceof ApiError)) return {};
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(e.fieldErrors)) if (v?.length) out[k] = v[0]!;
  if (Array.isArray(e.details.missing)) for (const k of e.details.missing as string[]) out[k] ??= "This is required.";
  return out;
}
