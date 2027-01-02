import { ApiError } from "@/lib/api";
import { formatDate } from "@/features/platform/format";
import { BLOCKED_TEXT } from "./constants";

const REFUND_REFUSED: Record<string, string> = {
  window: "The 14 days for a refund are over.",
  downloaded: "You downloaded this agent, so it can't be refunded.",
  used: "You used this agent, so it can't be refunded.",
  active_run: "A run is still going. Try again when it has finished.",
};

const resets = (e: ApiError) => (typeof e.details.resets_at === "string" ? ` You can run agents again after ${new Date(e.details.resets_at).toLocaleString("en-US", { month: "long", day: "numeric", hour: "numeric", minute: "2-digit" })}.` : "");

/** One sentence for a failed marketplace call. */
export function marketMessage(e: unknown): string {
  if (!(e instanceof ApiError)) return e instanceof Error && e.message ? e.message : "Something went wrong. Try again.";
  switch (e.code) {
    case "country_required":
    case "country_not_supported":
    case "state_required":
      return BLOCKED_TEXT[e.code];
    case "not_found":
      return "This was not found, or you do not have access to it.";
    case "refund_not_allowed":
      return REFUND_REFUSED[String(e.details.reason)] ?? e.message;
    case "run_quota_exceeded":
      return `You have reached the limit of runs for now.${resets(e)}`;
    case "ai_paused_budget":
      return `Agents are paused because this month's AI budget is nearly used up.${typeof e.details.until === "string" ? ` They start again on ${formatDate(e.details.until)}.` : ""}`;
    case "dispute_window_closed":
      return "The time to open a dispute about this purchase is over.";
    case "version_conflict":
      return "This listing was changed somewhere else. Reload the page to see the current version.";
    case "rate_limited":
      return `You're doing that too quickly.${e.retryAfterS ? ` Try again in ${e.retryAfterS} seconds.` : ""}`;
    default:
      return e.status >= 500 && e.code !== "provider_unavailable" ? "Something went wrong on our side. Try again." : (Object.values(e.fieldErrors)[0]?.[0] ?? e.message);
  }
}
