import { ApiError } from "@/lib/api";

/** One sentence for a failed deal call. Falls back to the server's own message, which is user-facing. */
export function dealMessage(e: unknown): string {
  if (!(e instanceof ApiError)) return "Something went wrong. Try again.";
  const field = Object.values(e.fieldErrors)[0]?.[0];
  switch (e.code) {
    case "network_error":
      return e.message;
    case "account_not_active":
      return "Finish setting up your account to use this.";
    case "forbidden_role":
      return "Only investors can start a deal.";
    case "startup_not_open":
      return "This startup is not open for new deals.";
    case "version_conflict":
      return "This was changed by the other party. The latest version is loaded; review it and try again.";
    case "deal_locked":
      return "Terms can no longer be changed on this deal.";
    case "deal_read_only":
      return "This deal was abandoned and is read-only.";
    case "deal_has_active_contract":
      return "This deal has a contract, so it can no longer be abandoned.";
    case "illegal_transition":
      return "This deal cannot move to that state right now.";
    case "term_invalid":
      return field ?? "That value is not valid for this term.";
    case "term_not_in_template":
      return "This term is not part of the contract template for this deal.";
    case "rate_limited":
      return `You're doing that too quickly.${e.retryAfterS ? ` Try again in ${e.retryAfterS} seconds.` : ""}`;
    case "agent_busy":
      return "Your agent is already working on this deal. Wait for its answer.";
    case "agent_daily_limit":
      return "You have reached today's limit of agent runs. It resets tomorrow.";
    case "output_not_actionable":
      return "Only a suggestion can be used.";
    case "summary_invalid":
      return "Confirm every required term before finalising the deal.";
    case "review_pending":
      return "The final review is still running. Try again in a moment.";
    case "duplicate_offer":
      return "An identical pending offer has already been submitted.";
    case "invalid_offer":
      return field ?? "Enter a valid investment amount and equity percentage.";
    case "cannot_respond_own_offer":
      return "Wait for the other party to respond to your offer.";
    case "offer_not_pending":
      return "This offer has already been responded to.";
    case "ai_paused":
      return "AI features are paused right now. You can keep negotiating without them.";
    case "ai_unavailable":
      return "The AI assistant is unavailable right now. Try again in a moment.";
    default:
      return e.status >= 500 ? "Something went wrong on our side. Try again." : (field ?? e.message);
  }
}
