import type { AdminDecision, BlockReason, Category, Delivery, ListingStatus, RunStatus, Tool } from "./types";

export const CATEGORY_LABEL: Record<Category, string> = { social_media: "Social media", outreach: "Outreach", customer_support: "Customer support", content_generation: "Content generation", other: "Other" };
export const DELIVERY_LABEL: Record<Delivery, string> = { hosted: "Runs on CrowdRaise", portable: "Download" };
export const TOOL_LABEL: Record<Tool, string> = { web_search: "Search the web", content_generation: "Write content", social_post_draft: "Draft social posts", email_draft: "Draft emails" };
export const SORT_OPTIONS: [string, string][] = [["popular", "Most used"], ["newest", "Newest"], ["rating", "Best rated"], ["price_asc", "Price, low to high"], ["price_desc", "Price, high to low"]];

export const STATUS_LABEL: Record<ListingStatus, string> = { draft: "Draft", pending_review: "In review", published: "On sale", rejected: "Changes needed", suspended: "Suspended", unpublished: "Not on sale" };
export const STATUS_TONE: Record<ListingStatus, string> = {
  draft: "bg-surface-muted text-on-surface-muted",
  pending_review: "bg-primary-container text-on-primary-container",
  published: "bg-success-container text-on-success-container",
  rejected: "bg-warning-container text-on-warning-container",
  suspended: "bg-error-container text-on-error-container",
  unpublished: "bg-surface-muted text-on-surface-muted",
};
export const RUN_LABEL: Record<RunStatus, string> = { queued: "Waiting to start", running: "Running", succeeded: "Finished", failed: "Failed" };
export const RUN_TONE: Record<RunStatus, string> = {
  queued: "bg-surface-muted text-on-surface-muted",
  running: "bg-primary-container text-on-primary-container",
  succeeded: "bg-success-container text-on-success-container",
  failed: "bg-error-container text-on-error-container",
};

export const BLOCKED_TEXT: Record<BlockReason, string> = {
  own_listing: "This is your own agent.",
  already_purchased: "You already have this agent.",
  country_required: "Add your country in your profile to get agents.",
  country_not_supported: "Agents are available to US residents only for now.",
  state_required: "Add your US state in your profile to get agents.",
};

/** What a seller can do in each status ("MKT-F01 as built"). */
export const EDITABLE: ListingStatus[] = ["draft", "published", "rejected", "unpublished"];
export const DECISIONS: Record<ListingStatus, AdminDecision["decision"][]> = { draft: [], pending_review: ["approve", "reject"], published: ["suspend"], rejected: [], suspended: ["reinstate"], unpublished: [] };

/** Limits of marketplace/constants.py. */
export const LIMITS = { titleMin: 5, title: 80, description: 5000, samples: 5, sample: 5000, promptMin: 20, prompt: 8000, tokensMin: 256, tokens: 8000, priceMin: 500, price: 1_000_000, feeMin: 10, fee: 100_000, review: 2000, reasonMin: 10, disputeMin: 20, topUpMin: 500, topUp: 100_000 };
