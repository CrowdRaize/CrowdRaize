/** Shapes of `/marketplace/*` (apps/core/crowdraise/marketplace/api/serializers.py). Money is integer cents in USD. */
export type Category = "social_media" | "outreach" | "customer_support" | "content_generation" | "other";
export type Delivery = "hosted" | "portable";

/** The JSON Schema subset of MKT-F01: one flat object of simple fields. */
export type FieldSchema = {
  type?: "string" | "number" | "integer" | "boolean";
  enum?: (string | number | boolean)[];
  title?: string;
  description?: string;
  default?: string | number | boolean;
  minLength?: number;
  maxLength?: number;
  minimum?: number;
  maximum?: number;
};
export type ObjectSchema = { type: "object"; title?: string; description?: string; properties: Record<string, FieldSchema>; required?: string[] };
export type Values = Record<string, unknown>;

export type ListingCard = {
  id: string;
  title: string;
  category: Category;
  delivery: Delivery;
  price_minor: number;
  per_run_fee_minor: number;
  currency: string;
  /** Shown instead of the prices while nothing is charged. */
  display: string | null;
  rating_avg: string | null;
  rating_count: number;
  run_count: number;
  seller_name: string;
};
export type Review = { id: string; rating: number; text: string; author: string; created_at: string; edited_at: string | null };
export type BlockReason = "own_listing" | "already_purchased" | "country_required" | "country_not_supported" | "state_required";
export type Listing = ListingCard & {
  description: string;
  inputs_schema: ObjectSchema;
  outputs_schema: ObjectSchema;
  samples: { text: string | null; image_url: string | null }[];
  version: number;
  published_at: string;
  seller: { id: string; name: string; headline: string; listing_count: number };
  reviews: { results: Review[]; next_cursor: string | null };
  viewer: { owns: boolean; purchase_id: string | null; can_buy: boolean; reason: BlockReason | null };
};

export type PurchaseStatus = "pending" | "paid" | "delivered" | "refunded" | "expired";
export type Purchase = {
  id: string;
  listing_id: string;
  title: string;
  category: Category;
  delivery: Delivery;
  version: number;
  latest_version: number | null;
  startup_id: string | null;
  status: PurchaseStatus;
  has_access: boolean;
  charged: boolean;
  amount_minor: number;
  currency: string;
  checkout_url: string | null;
  payment_started_at: string | null;
  paid_at: string | null;
  refundable_until: string | null;
  first_downloaded_at: string | null;
  review_id: string | null;
  created_at: string;
};
export type Refund = { refund_id: string; purchase_id: string; status: "pending" | "succeeded"; amount_minor: number; currency: string; created_at: string; completed_at: string | null };
export type PurchaseDetail = Purchase & {
  description: string;
  inputs_schema: ObjectSchema;
  outputs_schema: ObjectSchema;
  per_run_fee_minor: number;
  refund: Refund | null;
  open_dispute_id: string | null;
};
export type Checkout = { purchase_id: string; status: PurchaseStatus; checkout_url: string | null };
export type Download = { url: string; expires_at: string; filename: string; sha256: string; version: number };

export type RunStatus = "queued" | "running" | "succeeded" | "failed";
export type RunRow = {
  id: string;
  purchase_id: string;
  version: number;
  status: RunStatus;
  fee_minor: number;
  charge_status: "not_charged" | "charged" | "refunded";
  error: { code: string; message: string } | null;
  created_at: string;
  finished_at: string | null;
};
export type Run = RunRow & { inputs: Values; outputs: Values | null; ai_generated: boolean };

export type Credits = { balances: { currency: string; amount_minor: number; reserved_minor: number; available_minor: number }[]; charging_enabled: boolean };
export type CreditLine = { id: string; type: "top_up" | "agent_run" | "poc" | "other"; is_reversal: boolean; amount_minor: number; reference_id: string | null; created_at: string };

export type ListingStatus = "draft" | "pending_review" | "published" | "rejected" | "suspended" | "unpublished";
export type Tool = "web_search" | "content_generation" | "social_post_draft" | "email_draft";
export type Hosted = { system_prompt: string; tools: Tool[]; model: "standard" | "fast"; max_tokens_per_run: number };
export type Package = { document: string; filename: string; size_bytes: number; sha256: string; scan_status: string };
export type Sample = { text?: string; image_document?: string };
export type SellerCard = {
  id: string;
  title: string;
  category: Category;
  delivery: Delivery;
  status: ListingStatus;
  price_minor: number;
  per_run_fee_minor: number;
  review_reason: string;
  published_version: { version: number; price_minor: number; per_run_fee_minor: number; published_at: string } | null;
  rating_avg: string | null;
  rating_count: number;
  run_count: number;
  version: number;
  updated_at: string;
};
export type SellerListing = SellerCard & {
  description: string;
  inputs_schema: ObjectSchema | null;
  outputs_schema: ObjectSchema | null;
  sample_results: Sample[];
  hosted: Hosted | null;
  package: Package | null;
  has_unpublished_changes: boolean;
};
export type ListingInput = {
  title: string;
  category: Category;
  delivery: Delivery;
  description: string;
  inputs_schema?: ObjectSchema;
  outputs_schema?: ObjectSchema;
  sample_results: Sample[];
  price_minor: number;
  per_run_fee_minor: number;
  hosted?: Hosted;
  package_document?: string;
};

export type Figures = { currency: string; gross_minor: number; fees_minor: number; refunded_minor: number; net_minor: number };
export type Earnings = {
  totals: (Figures & { paid_out_minor: number; held_minor: number; pending_minor: number })[];
  listings: (Figures & { listing_id: string; title: string; run_count: number })[];
  next_payout_at: string;
  min_payout_minor: number;
};

type Seller = { id: string; full_name: string; status: string };
export type AdminCard = SellerCard & { seller: Seller; submitted_at: string | null };
export type AdminListing = Omit<SellerListing, "published_version"> & {
  seller: Seller;
  submitted_at: string | null;
  published_version: (NonNullable<SellerCard["published_version"]> & { content: Record<string, unknown>; package_document: string | null }) | null;
};
export type AdminDecision = { decision: "approve" | "reject" | "suspend" | "reinstate"; reason: string; version: number };
