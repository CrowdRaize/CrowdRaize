import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { err, me, mockApi, renderApp, resetApp, tokens } from "@/test/utils";
import { readDraft, toDraft } from "./listingForm";
import { initialValues, readForm, schemaProblem } from "./schema";
import type { ObjectSchema } from "./types";

const list = (results: unknown[], next_cursor: string | null = null) => ({ body: { results, next_cursor } });
const signedIn = (role: "founder" | "investor" | "engineer" | "admin", over = {}) => ({ "POST /auth/token/refresh": { body: tokens(me({ role, ...over })) } });
const INPUTS: ObjectSchema = {
  type: "object",
  properties: { company: { type: "string", title: "Company", maxLength: 100 }, posts: { type: "integer", title: "Number of posts", minimum: 1, maximum: 5 }, tone: { enum: ["Friendly", "Formal"], title: "Tone" }, emoji: { type: "boolean", title: "Use emoji" } },
  required: ["company", "posts"],
};
const OUTPUTS: ObjectSchema = { type: "object", properties: { text: { type: "string", title: "Post" } }, required: ["text"] };
const card = { id: "a1", title: "Post writer", category: "social_media", delivery: "hosted", price_minor: 2500, per_run_fee_minor: 50, currency: "USD", display: null, rating_avg: "4.50", rating_count: 2, run_count: 9, seller_name: "Eva E." };
const listing = (over = {}) => ({ ...card, description: "Writes posts.", inputs_schema: INPUTS, outputs_schema: OUTPUTS, samples: [{ text: "<b>Hello</b>", image_url: null }], version: 2, published_at: "2026-12-01T10:00:00Z", seller: { id: "s1", name: "Eva E.", headline: "", listing_count: 1 }, reviews: { results: [], next_cursor: null }, viewer: { owns: false, purchase_id: null, can_buy: true, reason: null }, ...over });
const purchase = (over = {}) => ({ id: "p1", listing_id: "a1", title: "Post writer", category: "social_media", delivery: "hosted", version: 2, latest_version: 2, startup_id: null, status: "paid", has_access: true, charged: true, amount_minor: 2500, currency: "USD", checkout_url: null, payment_started_at: null, paid_at: new Date().toISOString(), refundable_until: new Date(Date.now() + 864e5).toISOString(), first_downloaded_at: null, review_id: null, created_at: "2026-12-01T10:00:00Z", description: "", inputs_schema: INPUTS, outputs_schema: OUTPUTS, per_run_fee_minor: 50, refund: null, open_dispute_id: null, ...over });
const run = (over = {}) => ({ id: "r1", purchase_id: "p1", version: 2, status: "succeeded", fee_minor: 50, charge_status: "charged", error: null, created_at: "2026-12-02T10:00:00Z", finished_at: "2026-12-02T10:01:00Z", inputs: { company: "Acme" }, outputs: { text: "<img src=x> Hello" }, ai_generated: true, ...over });
const CREDITS = { body: { balances: [{ currency: "USD", amount_minor: 20, reserved_minor: 0, available_minor: 20 }], charging_enabled: true } };
const seller = (over = {}) => ({ id: "a1", title: "Post writer", category: "social_media", delivery: "hosted", status: "draft", price_minor: 2500, per_run_fee_minor: 0, review_reason: "", published_version: null, rating_avg: null, rating_count: 0, run_count: 0, version: 3, updated_at: "2026-12-01T10:00:00Z", description: "Writes posts.", inputs_schema: INPUTS, outputs_schema: OUTPUTS, sample_results: [], hosted: { system_prompt: "You write short posts for companies.", tools: [], model: "standard", max_tokens_per_run: 2000 }, package: null, has_unpublished_changes: true, ...over });
const EARNINGS = { body: { totals: [{ currency: "USD", gross_minor: 10000, fees_minor: 1000, refunded_minor: 0, net_minor: 9000, paid_out_minor: 0, held_minor: 4000, pending_minor: 5000 }], listings: [{ listing_id: "a1", title: "Post writer", run_count: 3, currency: "USD", gross_minor: 10000, fees_minor: 1000, refunded_minor: 0, net_minor: 9000 }], next_payout_at: "2027-01-04T07:00:00Z", min_payout_minor: 1000 } };

function stubLeaving() {
  const assign = vi.fn();
  vi.stubGlobal("location", { ...window.location, assign });
  return assign;
}
beforeEach(() => {
  vi.unstubAllGlobals();
  resetApp();
});

describe("form rules", () => {
  it("reads typed values by their type, leaves empty optional fields out and names what is wrong", () => {
    expect(readForm(INPUTS, { ...initialValues(INPUTS), company: "Acme", posts: "3", tone: "Formal" })).toEqual({ inputs: { company: "Acme", posts: 3, tone: "Formal", emoji: false }, errors: {} });
    expect(readForm(INPUTS, { company: " ", posts: "2.5" }).errors).toEqual({ company: "Fill in this field.", posts: "Enter a whole number." });
    expect(readForm(INPUTS, { company: "A", posts: "6" }).errors).toEqual({ posts: "Enter 5 or less." });
  });
  it.each([
    ["{", /not valid JSON/],
    ["[]", /Start with/],
    ['{"type":"object","properties":{}}', /at least one field/],
    ['{"type":"object","properties":{"a":{"type":"array"}}}', /must be one of/],
    ['{"type":"object","properties":{"a":{"type":"number","maxLength":3}}}', /properties\.a\.maxLength: is not supported/],
    ['{"type":"object","properties":{"a":{"type":"string"}},"required":["b"]}', /"b" is not one of the fields/],
  ])("finds the mistake in %s", (text, problem) => expect(schemaProblem(text)).toMatch(problem));
  it("turns a draft into a request and refuses a price below the minimum", () => {
    const d = { ...toDraft(), title: "My agent", price: "0", fee: "0.50" };
    expect(readDraft(d)).toMatchObject({ errors: {}, body: { price_minor: 0, per_run_fee_minor: 50 } });
    expect(readDraft(d).body).not.toHaveProperty("hosted");
    expect(readDraft({ ...d, price: "4.99" }).errors.price).toBeTruthy();
    expect(readDraft({ ...d, delivery: "portable", upload: { id: "d1", filename: "a.zip" } }).body).toMatchObject({ package_document: "d1", per_run_fee_minor: 0 });
  });
});

describe("browsing and buying", () => {
  it("keeps the filters in the address and sends them", async () => {
    const api = mockApi({ ...signedIn("investor"), "GET /marketplace/listings": list([card]) });
    const { router } = renderApp("/marketplace?category=social_media");
    expect(await screen.findByRole("link", { name: "Post writer" })).toHaveAttribute("href", "/marketplace/a1");
    expect(screen.getByText("$25.00")).toBeInTheDocument();
    await userEvent.type(screen.getByRole("searchbox", { name: "Search" }), "posts{Enter}");
    await waitFor(() => expect(router.state.location.search).toBe("?category=social_media&q=posts"));
    await waitFor(() => expect(api.find("GET", "/marketplace/listings").at(-1)!.search.toString()).toBe("q=posts&category=social_media"));
  });

  it("buys for a startup and goes to the payment page", async () => {
    const assign = stubLeaving();
    const api = mockApi({ ...signedIn("founder"), "GET /marketplace/listings/a1": { body: listing() }, "GET /marketplace/listings/a1/reviews": list([]), "GET /startups": list([{ id: "st1", name: "Acme" }]), "POST /marketplace/listings/a1/buy": { status: 201, body: { purchase_id: "p1", status: "pending", checkout_url: "https://pay.test/1" } } });
    renderApp("/marketplace/a1");
    expect(await screen.findByText("<b>Hello</b>")).toBeInTheDocument(); // text, never HTML
    await userEvent.selectOptions(await screen.findByLabelText("Get it for"), "Acme");
    await userEvent.click(screen.getByRole("button", { name: "Buy this agent" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://pay.test/1"));
    const [call] = api.find("POST", "/marketplace/listings/a1/buy");
    expect(call!.body).toEqual({ startup_id: "st1" });
    expect(call!.headers.get("Idempotency-Key")).toBeTruthy();
  });

  it("opens a free agent at once, and says why somebody can't get one", async () => {
    mockApi({ ...signedIn("investor"), "GET /marketplace/listings/a1": { body: listing({ display: "free during the pilot" }) }, "GET /marketplace/listings/a1/reviews": list([]), "POST /marketplace/listings/a1/buy": { status: 201, body: { purchase_id: "p1", status: "paid", checkout_url: null } }, "GET /marketplace/purchases/p1": { body: purchase() }, "GET /marketplace/purchases/p1/runs": list([]), "GET /marketplace/credits": CREDITS });
    const page = renderApp("/marketplace/a1");
    expect(await screen.findByText("Free during the pilot")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Get this agent" }));
    await waitFor(() => expect(page.router.state.location.pathname).toBe("/marketplace/purchases/p1"));
    page.unmount();
    resetApp();
    mockApi({ ...signedIn("investor"), "GET /marketplace/listings/a1": { body: listing({ viewer: { owns: false, purchase_id: null, can_buy: false, reason: "state_required" } }) }, "GET /marketplace/listings/a1/reviews": list([]) });
    renderApp("/marketplace/a1");
    expect(await screen.findByText(/add your us state/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /this agent/i })).not.toBeInTheDocument();
  });
});

describe("one of my agents", () => {
  const base = (p = purchase()) => ({ ...signedIn("founder"), "GET /marketplace/purchases/p1": { body: p }, "GET /marketplace/purchases/p1/runs": list([run()]), "GET /marketplace/credits": CREDITS });

  it("checks the form, starts a run and shows the answer as text with the AI label", async () => {
    const api = mockApi({ ...base(), "POST /marketplace/purchases/p1/runs": { status: 202, body: { run_id: "r1" } }, "GET /marketplace/runs/r1": { body: run() } });
    const { router } = renderApp("/marketplace/purchases/p1");
    expect(await screen.findByText(/only if the run succeeds/)).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Add credits" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(screen.getAllByText("Fill in this field.")).toHaveLength(2);
    expect(api.find("POST", "/marketplace/purchases/p1/runs")).toHaveLength(0);
    await userEvent.type(screen.getByLabelText("Company"), "Acme");
    await userEvent.type(screen.getByLabelText("Number of posts"), "3");
    await userEvent.click(screen.getByRole("button", { name: "Run" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/marketplace/purchases/p1/runs/r1"));
    expect(api.find("POST", "/marketplace/purchases/p1/runs")[0]!.body).toEqual({ inputs: { company: "Acme", posts: 3, emoji: false } });
    expect(await screen.findByText("<img src=x> Hello")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Result" })).getByText(/AI-generated/i)).toBeInTheDocument();
  });

  it("sends the buyer to credits when they run out, and says a failed run was free", async () => {
    mockApi({ ...base(), "GET /marketplace/runs/r2": { body: run({ id: "r2", status: "failed", outputs: null, charge_status: "not_charged", error: { code: "x", message: "The agent stopped." } }) }, "POST /marketplace/purchases/p1/runs": err(402, "insufficient_credits", "You don't have enough credits.") });
    renderApp("/marketplace/purchases/p1/runs/r2");
    expect(await screen.findByText(/The agent stopped\. You were not charged/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Company"), "Acme");
    await userEvent.type(screen.getByLabelText("Number of posts"), "3");
    await userEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByText(/don't have enough credits/)).toBeInTheDocument();
  });

  it("returns an unused agent with a reason", async () => {
    let returned = false;
    const refund = { refund_id: "f1", purchase_id: "p1", status: "pending", amount_minor: 2500, currency: "USD", created_at: "", completed_at: null };
    const api = mockApi({ ...base(), "GET /marketplace/purchases/p1": () => ({ body: returned ? purchase({ has_access: false, refund }) : purchase() }), "POST /marketplace/purchases/p1/refund": () => ((returned = true), { status: 202, body: refund }) });
    renderApp("/marketplace/purchases/p1");
    await userEvent.click(await screen.findByRole("button", { name: "Return this agent" }));
    await userEvent.type(screen.getByLabelText(/why are you returning/i), "Not for me");
    await userEvent.click(screen.getByRole("button", { name: "Return this agent" }));
    expect(await screen.findByText(/refund of \$25\.00 is being processed/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Run" })).not.toBeInTheDocument();
    expect(api.find("POST", "/marketplace/purchases/p1/refund")[0]!.body).toEqual({ reason: "Not for me" });
  });

  it("opens a dispute and writes a review after use", async () => {
    const api = mockApi({ ...base(purchase({ status: "delivered" })), "GET /marketplace/listings/a1/reviews": list([]), "POST /disputes": { status: 201, body: { id: "d1" } }, "POST /marketplace/listings/a1/reviews": { status: 201, body: { id: "v1", rating: 4, text: "", author: "x", created_at: "", edited_at: null } } });
    renderApp("/marketplace/purchases/p1");
    await userEvent.click(await screen.findByLabelText("4 stars"));
    await userEvent.click(screen.getByRole("button", { name: "Send review" }));
    await waitFor(() => expect(api.find("POST", "/marketplace/listings/a1/reviews")[0]!.body).toEqual({ rating: 4, text: "", purchase_id: "p1" }));
    expect(screen.queryByRole("button", { name: "Return this agent" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Report a problem" }));
    await userEvent.type(screen.getByLabelText(/what went wrong/i), "The answers are always empty.");
    await userEvent.click(screen.getByRole("button", { name: "Open a dispute" }));
    await waitFor(() => expect(api.find("POST", "/disputes")[0]!.body).toMatchObject({ subject_type: "purchase", subject_id: "p1", requested_outcome: "refund" }));
  });

  it("downloads the newest version of a portable agent", async () => {
    const assign = stubLeaving();
    const api = mockApi({ ...base(purchase({ delivery: "portable", latest_version: 3 })), "GET /marketplace/purchases/p1/download": { body: { url: "https://s3.test/a.zip", expires_at: "", filename: "a.zip", sha256: "ab12", version: 3 } } });
    renderApp("/marketplace/purchases/p1");
    await userEvent.click(await screen.findByRole("button", { name: "Download version 3" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://s3.test/a.zip"));
    expect(api.find("GET", "/marketplace/purchases/p1/download")[0]!.search.get("version")).toBe("latest");
  });

  it("never claims a payment from the return link alone", async () => {
    mockApi({ ...base(purchase({ status: "pending", has_access: false, paid_at: null, checkout_url: "https://pay.test/1" })) });
    renderApp("/marketplace/purchases/p1?result=success");
    expect(await screen.findByText("Confirming your payment")).toBeInTheDocument();
  });
});

describe("credits", () => {
  it("adds credits within the limits", async () => {
    const assign = stubLeaving();
    const api = mockApi({ ...signedIn("founder"), "GET /marketplace/credits": CREDITS, "GET /marketplace/credits/history": list([{ id: "h1", type: "agent_run", is_reversal: false, amount_minor: -50, reference_id: null, created_at: "2026-12-02T10:00:00Z" }]), "POST /marketplace/credits/top-up": { status: 201, body: { top_up_id: "t1", checkout_url: "https://pay.test/2" } } });
    renderApp("/marketplace/credits");
    expect(await screen.findByText("-$0.50")).toBeInTheDocument();
    const amount = screen.getByLabelText("Amount in US dollars");
    await userEvent.clear(amount);
    await userEvent.type(amount, "4");
    expect(screen.getByRole("button", { name: "Continue to payment" })).toBeDisabled();
    await userEvent.type(amount, "0");
    await userEvent.click(screen.getByRole("button", { name: "Continue to payment" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://pay.test/2"));
    expect(api.find("POST", "/marketplace/credits/top-up")[0]!.body).toEqual({ amount_minor: 4000 });
  });
});

describe("selling", () => {
  it("shows the engineer's home with earnings and the missing payout account", async () => {
    mockApi({ ...signedIn("engineer"), "GET /marketplace/seller/listings": list([seller({ status: "rejected", review_reason: "Explain the price." })]), "GET /marketplace/seller/earnings": EARNINGS, "GET /payouts/account": err(404, "not_found", "x") });
    renderApp("/app");
    expect(await screen.findByText("$50.00")).toBeInTheDocument();
    expect(await screen.findByText("Explain the price.")).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Set up your payout account" })).toHaveAttribute("href", "/settings/payouts");
    expect(screen.getByText(/1 of your agents needs a look/)).toBeInTheDocument();
  });

  it("saves with the version it was opened with, then sends to review", async () => {
    let version = 3;
    let status = "draft";
    const api = mockApi({
      ...signedIn("engineer"),
      "GET /marketplace/seller/listings/a1": () => ({ body: seller({ version, status }) }),
      "GET /marketplace/seller/listings": list([]),
      "PATCH /marketplace/seller/listings/a1": ({ body }) => ({ body: seller({ ...body, version: ++version }) }),
      "POST /marketplace/seller/listings/a1/submit": () => ((status = "pending_review"), { body: seller({ version, status }) }),
    });
    renderApp("/seller/listings/a1");
    const price = await screen.findByLabelText("One-time price in US dollars");
    await userEvent.clear(price);
    await userEvent.type(price, "30");
    expect(screen.getByRole("button", { name: "Send to review" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    expect(api.find("PATCH", "/marketplace/seller/listings/a1")[0]!.body).toMatchObject({ version: 3, price_minor: 3000 });
    await userEvent.click(screen.getByRole("button", { name: "Send to review" }));
    expect(await screen.findByText(/CrowdRaise is reviewing this/)).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toBeDisabled();
  });

  it("says what is wrong with a schema while typing and does not save it", async () => {
    const api = mockApi({ ...signedIn("engineer") });
    renderApp("/seller/listings/new");
    await userEvent.type(await screen.findByLabelText("Name"), "My agent");
    const schema = screen.getByLabelText("What they get back (JSON Schema)");
    await userEvent.clear(schema);
    await userEvent.type(schema, "nope");
    expect(screen.getByText("This is not valid JSON.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save draft" }));
    expect(screen.getByText(/some fields need a change/i)).toBeInTheDocument();
    expect(api.find("POST", "/marketplace/seller/listings")).toHaveLength(0);
  });

  it("lets an engineer set up payouts without the founder's wording", async () => {
    mockApi({ ...signedIn("engineer"), "GET /payouts/account": err(404, "not_found", "x") });
    renderApp("/settings/payouts");
    expect(await screen.findByRole("button", { name: "Set up payouts" })).toBeInTheDocument();
    expect(screen.queryByText(/milestone/i)).not.toBeInTheDocument();
  });

  it("keeps seller pages away from buyers", async () => {
    mockApi(signedIn("investor"));
    renderApp("/seller/earnings");
    expect(await screen.findByRole("heading", { name: /don't have access/i })).toBeInTheDocument();
  });
});

describe("admin review", () => {
  const admin = { admin: { is_super_admin: false, permissions: ["marketplace"] } };
  const reviewed = { ...seller({ status: "pending_review", title: "Post writer 2" }), seller: { id: "s1", full_name: "Eva E.", status: "active" }, submitted_at: "2026-12-01T10:00:00Z", published_version: { version: 1, price_minor: 1000, per_run_fee_minor: 0, published_at: "", content: { title: "Post writer", description: "Writes posts.", inputs_schema: INPUTS, outputs_schema: OUTPUTS }, package_document: null } };
  it("compares with the version on sale and sends the version that was read", async () => {
    const api = mockApi({ ...signedIn("admin", admin), "GET /admin/marketplace/listings": list([reviewed]), "GET /admin/marketplace/listings/a1": { body: reviewed }, "POST /admin/marketplace/listings/a1/decision": { body: reviewed } });
    renderApp("/admin/marketplace");
    await userEvent.click(await screen.findByRole("link", { name: "Post writer 2" }));
    expect(await screen.findByText("On sale now: $10.00")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Ask for changes" }));
    const send = screen.getByRole("button", { name: "Ask for changes" });
    expect(send).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/^Reason/), "Please explain the price.");
    await userEvent.click(send);
    await waitFor(() => expect(api.find("POST", "/admin/marketplace/listings/a1/decision")[0]!.body).toEqual({ decision: "reject", reason: "Please explain the price.", version: 3 }));
  });
  it("asks nothing of an admin without the permission", async () => {
    const api = mockApi(signedIn("admin", { admin: { is_super_admin: false, permissions: [] } }));
    renderApp("/admin/marketplace");
    expect(await screen.findByText(/don't have the marketplace permission/i)).toBeInTheDocument();
    expect(api.find("GET", "/admin/marketplace/listings")).toHaveLength(0);
  });
});
