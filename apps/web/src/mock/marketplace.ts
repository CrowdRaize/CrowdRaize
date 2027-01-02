/** Agent marketplace data of the mock backend. Free during the pilot, like the real one until charging is switched on. */
import type { Listing, ObjectSchema, PurchaseDetail, Run, SellerListing } from "@/features/marketplace/types";
import { day, page } from "./fixtures";

type Reply = { status: number; body: unknown };
const ok = (body: unknown, status = 200): Reply => ({ status, body });
const missing: Reply = { status: 404, body: { error: { code: "not_found", message: "Not found.", details: {} } } };

const INPUTS: ObjectSchema = {
  type: "object",
  properties: {
    company: { type: "string", title: "Company name", maxLength: 100 },
    topic: { type: "string", title: "What is the post about?", description: "One or two sentences are enough.", maxLength: 1000 },
    tone: { enum: ["Friendly", "Formal", "Playful"], title: "Tone" },
    emoji: { type: "boolean", title: "Use emoji" },
  },
  required: ["company", "topic"],
};
const OUTPUTS: ObjectSchema = { type: "object", properties: { post: { type: "string", title: "Post" }, hashtags: { type: "string", title: "Hashtags" } }, required: ["post"] };

const listing = (id: string, title: string, over: Partial<Listing> = {}): Listing => ({
  id, title, category: "social_media", delivery: "hosted", price_minor: 2500, per_run_fee_minor: 50, currency: "USD", display: "free during the pilot",
  rating_avg: "4.50", rating_count: 2, run_count: 128, seller_name: "Devon Park",
  description: "Writes a post for LinkedIn or X from a short description of your news.\n\nIt asks for the company, the topic and the tone, and returns one post that is ready to publish.",
  inputs_schema: INPUTS, outputs_schema: OUTPUTS,
  samples: [{ text: "We just opened our second warehouse in Denver. Orders placed before 2 pm now ship the same day.", image_url: null }],
  version: 3, published_at: day(-30), seller: { id: "eng-1", name: "Devon Park", headline: "Builds writing agents", listing_count: 2 },
  reviews: { results: [], next_cursor: null }, viewer: { owns: false, purchase_id: null, can_buy: true, reason: null }, ...over,
});
const REVIEWS = [
  { id: "rv1", rating: 5, text: "Saved me an hour every week.", author: "Priya Nair", created_at: day(-9), edited_at: null },
  { id: "rv2", rating: 4, text: "Good posts. I still shorten them a little.", author: "Tom Becker", created_at: day(-15), edited_at: day(-14) },
];

export type MockMarket = { listings: Listing[]; purchases: PurchaseDetail[]; runs: Run[]; mine: SellerListing[] };

const buy = (l: Listing, n: number): PurchaseDetail => ({
  id: `buy-${n}`, listing_id: l.id, title: l.title, category: l.category, delivery: l.delivery, version: l.version, latest_version: l.version, startup_id: null, status: "paid", has_access: true, charged: false,
  amount_minor: 0, currency: "USD", checkout_url: null, payment_started_at: null, paid_at: new Date().toISOString(), refundable_until: new Date(Date.now() + 14 * 86_400_000).toISOString(), first_downloaded_at: null, review_id: null,
  created_at: new Date().toISOString(), description: l.description, inputs_schema: l.inputs_schema, outputs_schema: l.outputs_schema, per_run_fee_minor: 0, refund: null, open_dispute_id: null,
});

const selling = (id: string, over: Partial<SellerListing>): SellerListing => ({
  id, title: "Post writer", category: "social_media", delivery: "hosted", status: "published", price_minor: 2500, per_run_fee_minor: 50, review_reason: "",
  published_version: { version: 3, price_minor: 2500, per_run_fee_minor: 50, published_at: day(-30) }, rating_avg: "4.50", rating_count: 2, run_count: 128, version: 7, updated_at: day(-3),
  description: "Writes a post for LinkedIn or X from a short description of your news.", inputs_schema: INPUTS, outputs_schema: OUTPUTS, sample_results: [{ text: "We just opened our second warehouse in Denver." }],
  hosted: { system_prompt: "You write short, factual social media posts for companies. Never invent facts.", tools: ["social_post_draft"], model: "standard", max_tokens_per_run: 2000 }, package: null, has_unpublished_changes: false, ...over,
});

export function createMarket(): MockMarket {
  const listings = [
    listing("ag-1", "Post writer"),
    listing("ag-2", "Investor outreach emails", { category: "outreach", rating_avg: null, rating_count: 0, run_count: 14 }),
    listing("ag-3", "Support desk starter kit", { category: "customer_support", delivery: "portable", per_run_fee_minor: 0, rating_avg: "4.00", rating_count: 1, run_count: 0 }),
  ];
  return {
    listings,
    purchases: [],
    runs: [],
    mine: [
      selling("ag-1", {}),
      selling("ag-4", { title: "Meeting summary", category: "content_generation", status: "rejected", review_reason: "Please describe what happens to the meeting notes after the run.", published_version: null, rating_avg: null, rating_count: 0, run_count: 0, has_unpublished_changes: true }),
    ],
  };
}

const EARNINGS = { totals: [{ currency: "USD", gross_minor: 41200, fees_minor: 4120, refunded_minor: 0, net_minor: 37080, paid_out_minor: 22500, held_minor: 9000, pending_minor: 5580 }], listings: [{ listing_id: "ag-1", title: "Post writer", run_count: 128, currency: "USD", gross_minor: 41200, fees_minor: 4120, refunded_minor: 0, net_minor: 37080 }], next_payout_at: day(6), min_payout_minor: 1000 };

/** Answers `/marketplace/*` and `/admin/marketplace/*`; null for any other path. */
export function marketplaceRoute(market: MockMarket, method: string, path: string, query: URLSearchParams, body: Record<string, unknown>): Reply | null {
  const admin = path.startsWith("/admin/marketplace/");
  if (!admin && !path.startsWith("/marketplace/")) return null;
  const [area, id, action] = path.replace(/^(\/admin)?\/marketplace\//, "").split("/");
  const get = method === "GET";
  if (admin) {
    const rows = market.mine.map((l) => ({ ...l, seller: { id: "eng-1", full_name: "Devon Park", status: "active" }, submitted_at: day(-1), published_version: l.published_version && { ...l.published_version, content: { ...l }, package_document: null } }));
    if (!id) return ok(page(rows.filter((l) => l.status === (query.get("status") ?? "pending_review"))));
    const l = market.mine.find((x) => x.id === id);
    if (!l) return missing;
    if (action === "decision") Object.assign(l, { status: { approve: "published", reject: "rejected", suspend: "suspended", reinstate: "published" }[String(body.decision)], review_reason: body.reason ?? "", version: l.version + 1 });
    return ok(rows.find((x) => x.id === id));
  }
  if (area === "listings") {
    if (!id) {
      const q = (query.get("q") ?? "").toLowerCase();
      return ok(page(market.listings.filter((l) => l.title.toLowerCase().includes(q) && ["category", "delivery"].every((k) => !query.get(k) || l[k as "category"] === query.get(k)) && Number(l.rating_avg ?? 0) >= Number(query.get("min_rating") ?? 0))));
    }
    const l = market.listings.find((x) => x.id === id);
    if (!l) return missing;
    if (action === "reviews") return get ? ok(page(id === "ag-1" ? REVIEWS : [])) : ok({ id: "rv-new", rating: body.rating, text: body.text, author: "You", created_at: day(0), edited_at: null }, 201);
    if (action === "buy") {
      const p = buy(l, market.purchases.length + 1);
      market.purchases.unshift(p);
      l.viewer = { owns: false, purchase_id: p.id, can_buy: false, reason: "already_purchased" };
      return ok({ purchase_id: p.id, status: p.status, checkout_url: null }, 201);
    }
    return ok(l);
  }
  if (area === "purchases") {
    if (!id) return ok(page(market.purchases));
    const p = market.purchases.find((x) => x.id === id);
    if (!p) return missing;
    if (action === "runs") {
      if (get) return ok(page(market.runs.filter((r) => r.purchase_id === id)));
      const r: Run = { id: `run-${market.runs.length + 1}`, purchase_id: p.id, version: p.version, status: "succeeded", fee_minor: 0, charge_status: "not_charged", error: null, created_at: new Date().toISOString(), finished_at: new Date().toISOString(), inputs: body.inputs as Run["inputs"], outputs: { post: "We have news to share. Our new product is out today, and the first ten customers get free onboarding.", hashtags: "#launch #startup" }, ai_generated: true };
      market.runs.unshift(r);
      p.status = "delivered";
      return ok({ run_id: r.id }, 202);
    }
    if (action === "refund") {
      Object.assign(p, { status: "refunded", has_access: false, refund: { refund_id: "rf1", purchase_id: p.id, status: "succeeded", amount_minor: 0, currency: "USD", created_at: day(0), completed_at: day(0) } });
      return ok(p.refund, 202);
    }
    return ok(p);
  }
  if (area === "runs") return ok(market.runs.find((r) => r.id === id) ?? null);
  if (area === "credits") return id === "history" ? ok(page([])) : ok({ balances: [{ currency: "USD", amount_minor: 0, reserved_minor: 0, available_minor: 0 }], charging_enabled: false });
  if (area === "seller" && id === "earnings") return ok(EARNINGS);
  if (area === "seller") {
    const [, , , listingId, step] = path.slice(1).split("/");
    if (!listingId) {
      if (get) return ok(page(market.mine));
      const made = selling(`ag-${market.mine.length + 10}`, { status: "draft", published_version: null, rating_avg: null, rating_count: 0, run_count: 0, version: 1, has_unpublished_changes: true, ...(body as Partial<SellerListing>) });
      market.mine.unshift(made);
      return ok(made, 201);
    }
    const l = market.mine.find((x) => x.id === listingId);
    if (!l) return missing;
    if (method === "DELETE") {
      market.mine.splice(market.mine.indexOf(l), 1);
      return { status: 204, body: null };
    }
    if (method === "PATCH") Object.assign(l, body, { version: l.version + 1, has_unpublished_changes: true });
    if (step === "submit") Object.assign(l, { status: "pending_review", review_reason: "", version: l.version + 1 });
    if (step === "unpublish") Object.assign(l, { status: "unpublished", published_version: null, version: l.version + 1 });
    return ok({ ...l });
  }
  return null;
}
