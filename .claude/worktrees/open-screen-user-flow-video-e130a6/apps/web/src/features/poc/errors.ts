import { ApiError } from "@/lib/api";

/** One sentence for a failed PoC call. The server's own message is used for anything not listed. */
export function pocMessage(e: unknown): string {
  if (!(e instanceof ApiError)) return "Something went wrong. Try again.";
  const field = Object.values(e.fieldErrors)[0]?.[0];
  switch (e.code) {
    case "network_error":
      return e.message;
    case "context_missing":
      return "Finish your pitch first. The demo is built from it.";
    case "generation_in_progress":
      return "Your demo is already being built.";
    case "poc_taken_down":
      return "This demo was taken down by CrowdRaise and cannot be changed.";
    case "poc_spec_invalid":
      return "We could not build a valid demo from this pitch. Try again, or add more detail to your pitch.";
    case "ai_paused":
      return "AI features are paused because this month's AI budget is nearly used up. Try again later.";
    case "poc_quota_exceeded":
      return "You have used this month's AI edits for this demo.";
    case "stale_base_version":
      return "A newer version exists. The latest one is loaded; try again.";
    case "nothing_to_undo":
      return "There is nothing to undo.";
    case "poc_purged":
      return "This demo's history was removed after it expired.";
    case "path_not_allowed":
      return "That change is not allowed in the visual editor.";
    case "patch_invalid":
      return "That change could not be applied.";
    case "poc_not_editable":
      return "This demo cannot be edited in its current state.";
    case "chat_patch_invalid":
      return "The AI suggested a change that is not valid, so nothing was changed. Try rephrasing.";
    case "chat_request_declined":
      return e.message;
    case "preview_expired":
      return "That preview expired. Ask for the change again.";
    case "preview_not_pending":
      return "That preview was already used or rejected.";
    case "poc_not_publishable":
      return "This demo cannot be published in its current state.";
    case "poc_check_failed":
      return "Fix the failed checks before publishing.";
    case "soft_failures_unacknowledged":
      return "Confirm the warnings before publishing.";
    case "asset_unavailable":
      return "An image used by the demo is unavailable. Re-upload it and try again.";
    case "not_live":
      return "This demo is not live.";
    case "not_expired":
      return "This demo has not expired.";
    case "member_limit_reached":
      return "A startup can have at most 10 editors.";
    case "cannot_remove_owner":
      return "The owner cannot be removed from the team.";
    case "forbidden_role":
      return "Only the startup owner can do this.";
    case "not_found":
      return "This demo was not found.";
    case "rate_limited":
      return `You're doing that too quickly.${e.retryAfterS ? ` Try again in ${e.retryAfterS} seconds.` : ""}`;
    default:
      return e.status >= 500 ? "Something went wrong on our side. Try again." : (field ?? e.message);
  }
}

/** The issues a failed publish names, when the server lists them. */
export function issuesOf(e: unknown): string[] {
  if (!(e instanceof ApiError)) return [];
  const list = e.details.fix_before_publishing ?? e.details.errors;
  if (!Array.isArray(list)) return [];
  return list.map((i) => (typeof i === "string" ? i : typeof i === "object" && i && "message" in i ? String((i as { message: unknown }).message) : "")).filter(Boolean);
}
