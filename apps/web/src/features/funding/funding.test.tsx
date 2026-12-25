import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { err, me, mockApi, renderApp, resetApp, tokens } from "@/test/utils";
import type { Handler } from "@/test/utils";
import type { Role } from "@/stores/auth";

beforeEach(() => {
  vi.unstubAllGlobals();
  resetApp();
});

const signedIn = (role: Role) => ({ "POST /auth/token/refresh": { body: tokens(me({ role })) } });

const contract = (over: Record<string, unknown> = {}) => ({
  id: "c1", deal_id: "d1", title: "LedgerMesh AI: SAFE agreement", status: "AWAITING_FUNDING", status_version: 3, on_hold: false, hold_source: null, funding_mode: "phased", currency: "USD", amount_minor: 50000000,
  startup: { id: "s1", name: "LedgerMesh AI" }, counterpart: { id: "u2", full_name: "Marcus Vance", role: "investor" },
  founder: { id: "u1", full_name: "Elena Rostova" }, investor: { id: "u2", full_name: "Marcus Vance" }, summary_version: 2, version: 1, terms_snapshot: {}, template_key: "", template_version: null,
  term_end_date: null, cooling_off_days: 14, cooling_off_started_at: null, esign_envelope_id: "", created_at: "2026-12-07T10:00:00Z", updated_at: "2026-12-07T10:00:00Z",
  countdowns: { cooling_off_ends_at: null, cooling_off_started_at: null, cooling_off_days: 14 }, pending_termination: null, open_dispute: null, ...over,
});
const phase = (seq: number, over: Record<string, unknown> = {}) => ({
  seq, amount_minor: 47500000, investor_fee_minor: 475000, processing_cost_minor: 2500, total_charged_minor: 47975000, amount_due_minor: 47977500, currency: "USD",
  due_at: "2026-12-14T23:59:59Z", opens_at: "2026-12-07T00:00:00Z", grace_ends_at: "2026-12-21T00:00:00Z", status: "scheduled", payment_started_at: null, paid_at: null,
  failure_reason: null, failure_kind: null, blocked_reason: null, refunded_minor: 0, ...over,
});
const instructions = (over: Record<string, unknown> = {}) => ({
  phase_seq: 1, phase_amount_minor: 47500000, platform_fee_minor: 475000, processing_cost_minor: 2500, total_charged_minor: 47975000, amount_due_minor: 47977500, platform_fee_investor_pct: "1.00",
  currency: "USD", due_at: "2026-12-14T23:59:59Z", checkout_url: "https://checkout.example.com/pay/pr_1", expires_at: "2026-12-20T10:00:00Z", payment_methods: ["us_bank_account"], status: "instructions_sent", ...over,
});
const fees = {
  contract_id: "c1", frozen: true, currency: "USD", platform_fee_investor_pct: "1.00", platform_fee_founder_pct: "2.00", investor_fees_minor: 950000, founder_fees_minor: 1000000,
  investor_fees_paid_minor: 475000, investor_fees_refunded_minor: 0, founder_fees_taken_minor: 0, per_phase: [],
  per_milestone: [{ seq: 1, release_amount_minor: 50000000, fee_minor: 1000000, net_to_founder_minor: 49000000 }],
};

const hub = (role: Role, phases: unknown[], extra: Record<string, Handler> = {}, over: Record<string, unknown> = {}) =>
  mockApi({
    ...signedIn(role),
    "GET /contracts/c1": { body: contract(over) },
    "GET /contracts/c1/held-payment": { body: { contract_id: "c1", balance_minor: 47500000, currency: "USD", status: "open", ready: true } },
    "GET /contracts/c1/phases": { body: { results: phases, next_cursor: null } },
    "GET /contracts/c1/fees": { body: fees },
    "GET /contracts/c1/refunds": { body: { results: [], next_cursor: null } },
    ...extra,
  });

describe("funding hub, investor", () => {
  it("shows the next payment with its full breakdown and the schedule", async () => {
    hub("investor", [phase(1, { status: "paid", paid_at: "2026-12-01T10:00:00Z" }), phase(2)]);
    renderApp("/contracts/c1/funding");
    expect(await screen.findByRole("heading", { name: /next payment: phase 2/i })).toBeInTheDocument();
    const pay = within(screen.getByRole("region", { name: /next payment/i }));
    expect(pay.getByText("$475,000.00")).toBeInTheDocument();
    expect(pay.getByText("$4,750.00")).toBeInTheDocument();
    expect(pay.getByText("$25.00")).toBeInTheDocument();
    expect(pay.getByText("$479,775.00")).toBeInTheDocument();
    expect(pay.getByRole("button", { name: /authorize ach debit of \$479,775\.00/i })).toBeEnabled();
    const stats = within(screen.getByLabelText("Held balance"));
    expect(stats.getAllByText("$475,000.00").length).toBeGreaterThanOrEqual(2); // held, and paid to date
  });

  it("starts the bank debit with an idempotency key and offers the checkout link", async () => {
    const api = hub("investor", [phase(1)], { "POST /contracts/c1/phases/1/funding-instructions": { body: instructions() } });
    const user = userEvent.setup();
    renderApp("/contracts/c1/funding");
    await user.click(await screen.findByRole("button", { name: /authorize ach debit/i }));
    const link = await screen.findByRole("link", { name: /continue to your bank/i });
    expect(link).toHaveAttribute("href", "https://checkout.example.com/pay/pr_1");
    expect(link).toHaveAttribute("rel", expect.stringContaining("noopener"));
    const call = api.find("POST", "/contracts/c1/phases/1/funding-instructions")[0]!;
    expect(call.headers.get("Idempotency-Key")).toBeTruthy();
    expect(call.body).toEqual({ method: "ach_debit" });
  });

  it("blocks payment and explains why when the investor is not eligible", async () => {
    hub("investor", [phase(1, { blocked_reason: "accreditation_required" })]);
    renderApp("/contracts/c1/funding");
    expect(await screen.findByText(/current accredited-investor verification/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /authorize ach debit/i })).toBeDisabled();
  });

  it("does not let a phase be paid before it opens", async () => {
    hub("investor", [phase(1, { opens_at: "2999-01-01T00:00:00Z" })]);
    renderApp("/contracts/c1/funding");
    expect(await screen.findByText(/this payment opens on/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /authorize ach debit/i })).toBeDisabled();
  });

  it("says why a payment failed and lets the investor retry", async () => {
    hub("investor", [phase(1, { status: "failed", failure_kind: "returned", failure_reason: "Insufficient funds (R01)" })]);
    renderApp("/contracts/c1/funding");
    expect(await screen.findByText(/your bank returned the debit/i)).toBeInTheDocument();
    expect(screen.getByText("Insufficient funds (R01)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /retry bank debit/i })).toBeEnabled();
  });

  it("shows a server refusal in words", async () => {
    hub("investor", [phase(1)], { "POST /contracts/c1/phases/1/funding-instructions": err(409, "contract_on_hold", "On hold.") });
    const user = userEvent.setup();
    renderApp("/contracts/c1/funding");
    await user.click(await screen.findByRole("button", { name: /authorize ach debit/i }));
    expect(await screen.findByText(/payments are paused/i)).toBeInTheDocument();
  });

  it("shows nothing to pay once every phase is settled", async () => {
    hub("investor", [phase(1, { status: "paid", paid_at: "2026-12-01T10:00:00Z" })]);
    renderApp("/contracts/c1/funding");
    expect(await screen.findByText(/nothing to pay on this contract/i)).toBeInTheDocument();
  });
});

describe("funding hub, founder", () => {
  it("is read-only: no pay button, and the fee table shows what the founder receives", async () => {
    hub("founder", [phase(1, { status: "paid", paid_at: "2026-12-01T10:00:00Z" })]);
    renderApp("/contracts/c1/funding");
    expect(await screen.findByRole("heading", { name: /payment schedule/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /ach debit/i })).toBeNull();
    expect(await screen.findByText("$490,000.00")).toBeInTheDocument();
    expect(screen.getByText("2.00%")).toBeInTheDocument();
  });

  it("lists refunds with the founder's amounts only", async () => {
    hub("founder", [phase(1)], {
      "GET /contracts/c1/refunds": { body: { results: [{ id: "r1", phase_seq: 1, amount_minor: 10000000, platform_fee_refunded_minor: null, total_refunded_minor: null, currency: "USD", reason: "termination", status: "succeeded", created_at: "2026-12-05T10:00:00Z" }], next_cursor: null } },
    });
    renderApp("/contracts/c1/funding");
    expect(await screen.findByText(/contract ended · phase 1/i)).toBeInTheDocument();
    expect(screen.getByText("$100,000.00")).toBeInTheDocument();
  });
});

describe("funding list", () => {
  it("puts contracts that need a payment first and links to the hub", async () => {
    mockApi({
      ...signedIn("investor"),
      "GET /contracts": { body: { results: [contract({ id: "c9", status: "ACTIVE", startup: { id: "s9", name: "Helios" } }), contract({ id: "c1" }), contract({ id: "c8", status: "PENDING_SIGNATURES", startup: { id: "s8", name: "Draftco" } })], next_cursor: null } },
    });
    renderApp("/funding");
    expect(await screen.findByText(/1 contract needs a payment/i)).toBeInTheDocument();
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2); // the unsigned contract is not listed
    expect(within(rows[0]!).getByRole("link", { name: /pay now/i })).toHaveAttribute("href", "/contracts/c1/funding");
    await waitFor(() => expect(within(rows[1]!).getByRole("link", { name: /view funding/i })).toHaveAttribute("href", "/contracts/c9/funding"));
  });
});
