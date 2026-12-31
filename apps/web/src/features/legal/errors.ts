import { ApiError } from "@/lib/api";

export function legalMessage(e: unknown): string {
  if (!(e instanceof ApiError)) return "Something went wrong. Try again.";
  switch (e.code) {
    case "rate_limited":
      return typeof e.details.limit === "number"
        ? `You have used today's ${e.details.limit} legal questions. You can ask again tomorrow.`
        : "You're doing that too quickly. Try again in a moment.";
    case "deal_closed":
      return "This deal has ended, so no new legal guidance can be written.";
    case "ai_quota_exceeded":
      return "You have used today's AI allowance. You can try again tomorrow.";
    default:
      return jobMessage(e.code) ?? (e.status >= 500 ? "Something went wrong on our side. Try again." : (Object.values(e.fieldErrors)[0]?.[0] ?? e.message));
  }
}

/** Codes a failed call and a failed job share. */
export function jobMessage(code: string): string | null {
  switch (code) {
    case "ai_paused":
      return "AI features are paused right now.";
    case "ai_unavailable":
      return "The AI is unavailable right now. Try again in a moment.";
    case "ai_invalid_output":
      return "The AI did not give a usable answer. Try again.";
    case "ai_quota_exceeded":
      return "You have used today's AI allowance. You can try again tomorrow.";
    default:
      return null;
  }
}
