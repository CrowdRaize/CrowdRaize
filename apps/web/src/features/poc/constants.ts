import type { CheckStatus, PocStatus } from "./types";

export const STATUS_LABEL: Record<PocStatus, string> = { generating: "Building", draft: "Draft", live: "Live", unpublished: "Unpublished", taken_down: "Taken down", expired: "Expired" };
export const STATUS_TONE: Record<PocStatus, string> = {
  generating: "bg-primary-container text-on-primary-container",
  draft: "bg-surface-muted text-on-surface",
  live: "bg-success-container text-on-success-container",
  unpublished: "bg-warning-container text-on-warning-container",
  taken_down: "bg-error-container text-on-error-container",
  expired: "bg-surface-muted text-on-surface-muted",
};
export const CHECK_LABEL: Record<CheckStatus | "pending", string> = { pass: "Checks passed", soft_fail: "Warnings", hard_fail: "Failed checks", pending: "Not checked" };
export const CHECK_TONE: Record<CheckStatus | "pending", string> = {
  pass: "bg-success-container text-on-success-container",
  soft_fail: "bg-warning-container text-on-warning-container",
  hard_fail: "bg-error-container text-on-error-container",
  pending: "bg-surface-muted text-on-surface-muted",
};
export const SOURCE_LABEL: Record<string, string> = { ai: "Built by AI", generation: "Built by AI", visual: "Visual edit", chat: "AI edit", undo: "Undo", rollback: "Restored", system: "System" };
/** A PoC in these states can be edited and previewed. */
export const EDITABLE: PocStatus[] = ["draft", "live", "unpublished"];
