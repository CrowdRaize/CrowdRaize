import { formatDate } from "@/features/platform/format";
import { startupMessage } from "@/features/startups/errors";
import { ApiError } from "@/lib/api";

export function mentorMessage(e: unknown): string {
  if (e instanceof ApiError) {
    switch (e.code) {
      case "network_error":
        return "The connection was lost. If your mentor already answered, the reply appears above; otherwise send your question again.";
      case "turn_in_progress":
        return "Your mentor is still answering another question. Wait for that reply, then send this one.";
      case "ai_quota_exceeded":
        return "You have used today's AI allowance. You can ask again tomorrow; your action items still work.";
      case "ai_paused": {
        const until = typeof e.details.until === "string" ? ` until ${formatDate(e.details.until)}` : "";
        return `Your mentor is paused${until}. You can still read the conversation and update your action items.`;
      }
      case "illegal_transition":
        return "This item was changed somewhere else. The list now shows its current state.";
    }
  }
  return startupMessage(e);
}
