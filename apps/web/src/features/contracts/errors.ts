import { ApiError } from "@/lib/api";

/** One sentence for a failed contract, termination or dispute call. */
export function contractMessage(e: unknown): string {
  if (!(e instanceof ApiError)) return "Something went wrong. Try again.";
  const field = Object.values(e.fieldErrors)[0]?.[0];
  switch (e.code) {
    case "network_error":
      return e.message;
    case "account_not_active":
      return "Finish setting up your account to use this.";
    case "contract_on_hold":
      return "This contract is on hold, so it cannot change right now. CrowdRaise will update you when the hold is cleared.";
    case "illegal_transition":
      return "The contract is not in a state where this is possible.";
    case "termination_request_exists":
      return "A termination request is already waiting for an answer.";
    case "cannot_agree_own_request":
      return "The other party has to agree to your request.";
    case "termination_request_closed":
      return "This termination request is already closed.";
    case "termination_request_expired":
      return "This termination request expired. Either party can send a new one.";
    case "dispute_already_open":
      return "A dispute is already open on this contract.";
    case "dispute_window_closed":
      return "The window to raise this dispute has closed.";
    case "forbidden_role":
      return "You are not allowed to do this on this contract.";
    case "file_not_ready":
      return "An attached file is still being scanned. Try again in a moment.";
    case "version_conflict":
      return "This contract changed while you were working. The latest version is loaded; try again.";
    case "invalid_clauses":
      return field ?? "Check each clause title and body and try again.";
    case "draft_version_conflict":
      return "A newer draft version was saved. Review the latest version before approving.";
    case "review_pending":
      return "The AI review of this draft has not finished yet. Try again in a minute.";
    case "review_not_passed":
      return "The AI review found problems in this draft. Edit the clauses or regenerate the draft.";
    case "numeric_mismatch":
      return "The contract text does not match the agreed numbers. Correct the clauses or regenerate the draft.";
    case "template_diff":
      return "This draft no longer matches its approved template. Regenerate the draft.";
    case "unmapped_term":
      return "The approved contract template has no place for some of your agreed terms. Reopen the deal to change them.";
    case "missing_required_term":
      return "The approved contract template needs a term you have not agreed on yet. Reopen the deal to add it.";
    case "pdf_integrity_failed":
      return "The draft PDF could not be verified. Regenerate the draft and try again.";
    case "ai_paused":
    case "ai_unavailable":
      return "AI drafting is currently unavailable; a structured draft will be prepared instead.";
    case "sandbox_signer_required":
      return "E-signature sandbox mode requires @boldsign.dev test emails. Draft approval is already recorded.";
    case "provider_not_configured":
      return "External e-signature is not configured in this environment. Both parties' draft approvals are recorded.";
    case "rate_limited":
      return `You're doing that too quickly.${e.retryAfterS ? ` Try again in ${e.retryAfterS} seconds.` : ""}`;
    default:
      return e.status >= 500 ? "Something went wrong on our side. Try again." : (field ?? e.message);
  }
}
