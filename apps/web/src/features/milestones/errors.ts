import { BLOCKED_TEXT } from "@/features/funding/errors";
import { ApiError } from "@/lib/api";

/** One sentence for a failed milestone, payout or statement call. */
export function milestoneMessage(e: unknown): string {
  if (!(e instanceof ApiError)) return e instanceof Error && e.message ? e.message : "Something went wrong. Try again.";
  switch (e.code) {
    case "contract_not_active":
      return "The contract is not active, so its milestones cannot change right now.";
    case "contract_on_hold":
      return "This contract is on hold, so evidence cannot be sent now.";
    case "dispute_open":
      return "This contract has an open dispute, so its milestones are paused.";
    case "milestone_escalated":
      return "The review time ran out. A CrowdRaise administrator is now deciding this milestone.";
    case "invalid_status_transition":
      return "This milestone was changed somewhere else. The page now shows its current state.";
    case "country_not_supported":
      return "Payouts are currently available to founders in the US only.";
    case "state_required":
    case "country_required":
      return BLOCKED_TEXT[e.code];
    case "not_found":
      return "This was not found, or you do not have access to it.";
    case "rate_limited":
      return `You're doing that too quickly.${e.retryAfterS ? ` Try again in ${e.retryAfterS} seconds.` : ""}`;
    default:
      return e.status >= 500 ? "Something went wrong on our side. Try again." : (Object.values(e.fieldErrors)[0]?.[0] ?? e.message);
  }
}
