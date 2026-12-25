import { ApiError } from "@/lib/api";
import { formatDate } from "@/features/platform/format";

/** One sentence for a failed startup / pitch call. Falls back to the server's own message, which is user-facing. */
export function startupMessage(e: unknown): string {
  if (!(e instanceof ApiError)) return "Something went wrong. Try again.";
  switch (e.code) {
    case "network_error":
      return e.message;
    case "account_not_active":
      return "Finish setting up your account to use this.";
    case "forbidden_role":
      return "Only founders can do this.";
    case "version_conflict":
      return "This startup was changed somewhere else. Reload the page and try again.";
    case "ai_paused": {
      const until = typeof e.details.until === "string" ? ` until ${formatDate(e.details.until)}` : "";
      return `AI features are paused${until}. You can keep editing; AI replies resume afterwards.`;
    }
    case "ai_unavailable":
      return "The AI assistant is unavailable right now. Nothing was saved; try again in a moment.";
    case "ai_invalid_output":
      return "The AI assistant gave an unusable answer. Nothing was saved; send your message again.";
    case "turn_in_progress":
      return "Your previous message is still being processed. Wait for the reply, then send again.";
    case "rate_limited":
      return `You're sending messages too quickly.${e.retryAfterS ? ` Try again in ${e.retryAfterS} seconds.` : ""}`;
    case "pitch_incomplete":
      return "Finish all nine pitch steps before generating documents.";
    case "feasibility_required":
      return "The feasibility report is generated first. Generate it before the other documents.";
    case "generation_in_progress":
      return "Documents are already being generated.";
    case "file_not_ready":
      return "The file is still being scanned. Try again in a moment.";
    case "startup_not_draft":
      return "Only draft startups can be deleted.";
    case "form_d_not_due":
      return "Form D can be recorded only after the first sale.";
    default:
      return e.status >= 500 ? "Something went wrong on our side. Try again." : e.message;
  }
}
