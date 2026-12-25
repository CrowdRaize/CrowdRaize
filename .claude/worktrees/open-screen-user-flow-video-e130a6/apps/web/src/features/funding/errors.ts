import { ApiError } from "@/lib/api";
import { formatDate } from "@/features/platform/format";
import type { BlockedReason } from "./types";

export const BLOCKED_TEXT: Record<BlockedReason, string> = {
  accreditation_required: "You need a current accredited-investor verification before you can fund. Complete or renew it in your profile.",
  country_required: "Add your country in your profile to use payments.",
  country_not_supported: "Investing on CrowdRaise is currently available to US residents only.",
  state_required: "Add your US state in your profile to continue.",
};

/** One sentence for a failed funding call. */
export function fundingMessage(e: unknown): string {
  if (!(e instanceof ApiError)) return "Something went wrong. Try again.";
  switch (e.code) {
    case "network_error":
      return e.message;
    case "held_payments_disabled":
      return "Payments are not switched on yet. Nothing was charged.";
    case "contract_on_hold":
      return "This contract is on hold, so payments are paused. CrowdRaise will update you when it is cleared.";
    case "held_payment_missing":
      return "The account that holds this contract's money is still being set up. Try again in a few minutes.";
    case "phase_not_open": {
      const at = e.details.opens_at;
      return typeof at === "string" ? `This payment opens on ${formatDate(at)}.` : "This payment cannot be made yet.";
    }
    case "invalid_status_transition":
      return "This payment is already settled, so there is nothing more to pay.";
    case "method_not_allowed":
      return "Investments can only be paid by ACH bank debit.";
    case "accreditation_required":
    case "country_required":
    case "country_not_supported":
    case "state_required":
      return BLOCKED_TEXT[e.code];
    case "forbidden_role":
      return "Only the investor on this contract can pay.";
    case "not_found":
      return "This contract was not found.";
    case "rate_limited":
      return `You're doing that too quickly.${e.retryAfterS ? ` Try again in ${e.retryAfterS} seconds.` : ""}`;
    default:
      return e.status >= 500 ? "Something went wrong on our side. Try again." : e.message;
  }
}
