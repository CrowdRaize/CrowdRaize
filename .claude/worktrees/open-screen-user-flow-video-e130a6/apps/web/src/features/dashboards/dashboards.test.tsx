import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { err, me, mockApi, renderApp, resetApp, tokens } from "@/test/utils";
import { cumulative, dollars, niceCeil } from "./format";

class FakeSocket {
  static all: FakeSocket[] = [];
  static OPEN = 1;
  readyState = 1;
  onopen: (() => void) | null = null;
  onmessage: ((m: { data: string }) => void) | null = null;
  onclose: ((e: { code: number }) => void) | null = null;
  constructor(public url: string, public protocols: string[]) {
    FakeSocket.all.push(this);
    queueMicrotask(() => this.onopen?.());
  }
  send() {}
  close() {}
  push(type: string, data: Record<string, unknown>) {
    this.onmessage?.({ data: JSON.stringify({ channel: this.url, type, data, ts: "x" }) });
  }
}

beforeEach(() => {
  vi.unstubAllGlobals();
  FakeSocket.all = [];
  vi.stubGlobal("WebSocket", FakeSocket);
  resetApp();
});

const founder = { "POST /auth/token/refresh": { body: tokens(me({ role: "founder" })) } };

const startup = (over: Record<string, unknown> = {}) => ({
  id: "s1", name: "LedgerMesh AI", slug: "ledgermesh-ai", tagline: "", industry: "fintech", stage: "series_a", status: "published", currency: "USD",
  equity_offered_pct: "10.00", funding_ask_minor: 800000000, raised_minor: 95000000, held_minor: 47500000, released_minor: 20000000,
  funding_progress_pct: "11.88", committed_minor: 95000000, committed_investors: 4, round: { round_type: "Series A", opens_on: null, closes_on: null, days_remaining: 30, is_active: true },
  pitch_views: { views: 120, unique_viewers: 40, window_days: 180 }, live_demo_url: null,
  offers: [{ deal_id: "d1", investor: { id: "u9", short_name: "Apex H." }, status: "open", updated_at: "2026-12-07T10:00:00Z" }], offers_total: 1, ...over,
});
const contract = (over: Record<string, unknown> = {}) => ({
  id: "c1aaaaaa-0000-4000-8000-000000000001", startup: { id: "s1", name: "LedgerMesh AI" }, investor: { id: "u2", full_name: "Marcus Vance" }, status: "ACTIVE", on_hold: false,
  amount_minor: 95000000, currency: "USD", funded_minor: 95000000, held_minor: 47500000, released_minor: 20000000,
  current_milestone: { id: "m2", seq: 2, title: "SOC 2 audit", status: "rejected", due_at: "2026-12-10T00:00:00Z", overdue: false },
  next_deadline: { kind: "milestone", ref_id: "m2", seq: 2, due_at: "2026-12-10T00:00:00Z", overdue: false }, ...over,
});
const dashboard = (over: Record<string, unknown> = {}) => ({
  as_of: "2026-12-08T10:00:00Z",
  metrics: { total_raised: { USD: 95000000 }, held_balance: { USD: 47500000 }, released: { USD: 20000000 }, fees_deducted: {}, refunded: {}, committed: { USD: 95000000 }, active_contracts: 1, active_investors: 1, pending_offers: 3, deals: { open: 2, summary_pending: 1, agreed: 0, contracting: 0 }, pitch_views: null },
  startups: [startup()], contracts: [contract()],
  milestones_timeline: [{ id: "m2", contract_id: "c1", startup_id: "s1", seq: 2, title: "SOC 2 audit", due_at: "2026-12-10T00:00:00Z", status: "rejected", release_amount_minor: 47500000, currency: "USD", overdue: false }],
  funding_series: [{ date: "2026-10-01", currency: "USD", amount_minor: 25000000 }, { date: "2026-11-01", currency: "USD", amount_minor: 70000000 }],
  activity: [{ kind: "contract.state", text: "Your contract with Marcus V. for LedgerMesh AI is now active.", at: "2026-12-07T10:00:00Z", link: "/contracts/c1" }], ...over,
});

describe("dashboard helpers", () => {
  it("formats minor units as whole dollars and builds a running total", () => {
    expect(dollars(95000000)).toBe("$950,000");
    expect(cumulative([{ date: "2026-11-01", currency: "USD", amount_minor: 70 }, { date: "2026-10-01", currency: "USD", amount_minor: 25 }, { date: "2026-10-02", currency: "EUR", amount_minor: 9 }]).map((p) => p.total)).toEqual([25, 95]);
    expect(niceCeil(95000000)).toBe(100000000);
  });
});

describe("founder dashboard", () => {
  it("renders the metric strip, pipeline, breakdown, actions and the contracts table from one response", async () => {
    mockApi({ ...founder, "GET /dashboards/founder": { body: dashboard() } });
    renderApp("/app");
    const strip = within(await screen.findByLabelText("Key fundraising metrics"));
    expect(strip.getByText("$950,000")).toBeInTheDocument();
    expect(strip.getByText("11.88% of target")).toBeInTheDocument();
    expect(strip.getByText("$8,000,000")).toBeInTheDocument();
    expect(strip.getByText("$7,050,000")).toBeInTheDocument();
    expect(strip.getByText("4")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Negotiating: 2" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /cumulative capital raised/i })).toBeInTheDocument();
    const actions = within(screen.getByRole("region", { name: "Upcoming actions" }));
    expect(actions.getByText(/apex h\. · open offer/i)).toBeInTheDocument();
    expect(actions.getByRole("link", { name: /open deal room/i })).toHaveAttribute("href", "/deals/d1");
    expect(actions.getByText(/milestone due/i)).toBeInTheDocument();
    const table = within(screen.getByRole("region", { name: "Contracts and offers" }));
    expect(table.getByText("CR-C1AAAAAA")).toBeInTheDocument();
    expect(table.getByRole("link", { name: "Open" })).toHaveAttribute("href", "/contracts/c1aaaaaa-0000-4000-8000-000000000001");
  });

  it("separates its sections into spaced cards and greets the founder", async () => {
    mockApi({ ...founder, "GET /dashboards/founder": { body: dashboard() } });
    const { container } = renderApp("/app");
    await screen.findByLabelText("Key fundraising metrics");
    expect(container.querySelector(".tabular-nums.gap-gutter-lg")).not.toBeNull();
    expect(container.querySelectorAll(".rounded-md.border.bg-surface-card").length).toBeGreaterThanOrEqual(4);
    expect(within(screen.getByRole("region", { name: "Welcome" })).getByRole("heading", { name: /^good (morning|afternoon|evening), elena$/i })).toBeInTheDocument();
  });

  it("lets the founder switch startups and updates the numbers", async () => {
    mockApi({ ...founder, "GET /dashboards/founder": { body: dashboard({ startups: [startup(), startup({ id: "s2", name: "LedgerMesh Labs", raised_minor: 0, funding_progress_pct: "0.00", committed_investors: 0, offers: [], offers_total: 0 })] }) } });
    renderApp("/app");
    await userEvent.selectOptions(await screen.findByLabelText("Active startup"), "s2");
    expect(within(screen.getByLabelText("Key fundraising metrics")).getByText("0.00% of target")).toBeInTheDocument();
    expect(screen.getByText(/nothing needs your attention/i)).toBeInTheDocument();
    expect(screen.getByText(/no contracts yet/i)).toBeInTheDocument();
  });

  it("shows overdue payments and holds first in the actions", async () => {
    mockApi({
      ...founder,
      "GET /dashboards/founder": { body: dashboard({ contracts: [contract({ status: "AWAITING_FUNDING", next_deadline: { kind: "phase", ref_id: "p1", seq: 1, due_at: "2026-12-01T00:00:00Z", overdue: true } }), contract({ id: "c2bbbbbb-0000-4000-8000-000000000002", on_hold: true })] }) },
    });
    renderApp("/app");
    const actions = within(await screen.findByRole("region", { name: "Upcoming actions" }));
    const tags = actions.getAllByText(/on hold|payment overdue|negotiation/i).map((n) => n.textContent);
    expect(tags[0]).toBe("On hold");
    expect(tags).toContain("Payment overdue");
  });

  it("welcomes a new founder with first-visit wording", async () => {
    mockApi({ ...founder, "GET /dashboards/founder": { body: dashboard({ startups: [], contracts: [], milestones_timeline: [], activity: [] }) } });
    renderApp("/app");
    expect(await screen.findByRole("heading", { name: /welcome to crowdraise, elena/i })).toBeInTheDocument();
  });

  it("guides a founder with no startup to create one", async () => {
    mockApi({ ...founder, "GET /dashboards/founder": { body: dashboard({ startups: [], contracts: [], milestones_timeline: [], activity: [] }) } });
    renderApp("/app");
    expect(await screen.findByRole("link", { name: /create your first pitch/i })).toHaveAttribute("href", "/startups/new");
  });

  it("refetches when the server says the dashboard changed", async () => {
    const api = mockApi({ ...founder, "GET /dashboards/founder": { body: dashboard() } });
    renderApp("/app");
    await screen.findByLabelText("Key fundraising metrics");
    const before = api.find("GET", "/dashboards/founder").length;
    act(() => FakeSocket.all.find((s) => s.url.includes("/ws/dashboard:"))!.push("dashboard.invalidate", { sections: ["metrics"] }));
    await vi.waitFor(() => expect(api.find("GET", "/dashboards/founder").length).toBeGreaterThan(before));
  });

  it("shows an error with a retry", async () => {
    mockApi({ ...founder, "GET /dashboards/founder": err(500, "internal_error", "boom") });
    renderApp("/app");
    expect(await screen.findByText(/your dashboard did not load/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /try again/i })).toBeInTheDocument();
  });
});

const investor = { "POST /auth/token/refresh": { body: tokens(me({ role: "investor" })) } };
const investment = (over: Record<string, unknown> = {}) => ({
  contract_id: "c1aaaaaa-0000-4000-8000-000000000001", startup: { id: "s1", name: "LedgerMesh AI", slug: "l", industry: "ai_ml", stage: "mvp" }, status: "AWAITING_FUNDING", on_hold: false,
  currency: "USD", amount_minor: 70000000, deployed_minor: 22500000, held_minor: 47500000, released_minor: 0, fees_paid_minor: 225000, refunded_minor: 0, returns_minor: 0,
  next_milestone: null, next_deadline: { kind: "phase", ref_id: "p2", seq: 2, due_at: "2026-12-14T00:00:00Z", overdue: false }, last_distribution: null, indicator: "on_track", ...over,
});
const investorData = (over: Record<string, unknown> = {}) => ({
  as_of: "2026-12-08T10:00:00Z",
  metrics: { deployed: { USD: 22500000 }, released: { USD: 0 }, held_balance: { USD: 47500000 }, fees_paid: { USD: 225000 }, refunded: { USD: 0 }, total_returns: { USD: 0 }, roi_pct: { USD: "0.00" }, committed: { USD: 145000000 }, startups_count: 2, active_contracts: 2, deals: { open: 2, summary_pending: 0, agreed: 0, contracting: 0 }, active_deals: 2, awaiting_my_review: 1 },
  portfolio_health: { worst: "at_risk", counts: { on_track: 1, at_risk: 1, off_track: 0, unknown: 0 } },
  investments: [investment(), investment({ contract_id: "c2bbbbbb-0000-4000-8000-000000000002", startup: { id: "s2", name: "Helios", slug: "h", industry: "cleantech", stage: "mvp" }, status: "ACTIVE", amount_minor: 75000000, indicator: "at_risk", next_deadline: null })],
  ...over,
});

describe("investor dashboard", () => {
  it("shows capital, allocation by sector, health and the portfolio on one surface", async () => {
    mockApi({ ...investor, "GET /dashboards/investor": { body: investorData() } });
    const { container } = renderApp("/app");
    const strip = within(await screen.findByLabelText("Investor portfolio metrics"));
    expect(strip.getByText("$1,450,000")).toBeInTheDocument();
    expect(strip.getByText("$475,000 held in tranches")).toBeInTheDocument();
    expect(strip.getByText("1 milestone review open")).toBeInTheDocument();
    expect(strip.getByText("$475,000")).toBeInTheDocument(); // pending funding: 700,000 - 225,000
    expect(screen.getByRole("img", { name: /ai \/ ml: 48 percent/i })).toBeInTheDocument();
    expect(screen.getByText("At risk: 1")).toBeInTheDocument();
    const table = within(screen.getByRole("region", { name: "Investment portfolio" }));
    expect(table.getByText("LedgerMesh AI")).toBeInTheDocument();
    expect(table.getAllByRole("link", { name: "Open" })[0]).toHaveAttribute("href", "/contracts/c1aaaaaa-0000-4000-8000-000000000001");
    expect(container.querySelector(".tabular-nums.gap-gutter-lg")).not.toBeNull();
    expect(container.querySelectorAll(".rounded-md.border.bg-surface-card").length).toBeGreaterThanOrEqual(4);
  });

  it("puts payments and holds that need action in the attention list", async () => {
    mockApi({ ...investor, "GET /dashboards/investor": { body: investorData({ investments: [investment(), investment({ contract_id: "c3", startup: { id: "s3", name: "ArcGrid", slug: "a", industry: "cleantech", stage: "mvp" }, on_hold: true })] }) } });
    renderApp("/app");
    const list = within(await screen.findByRole("region", { name: "Needs your attention" }));
    const tags = list.getAllByText(/on hold|payment due|payment overdue/i).map((n) => n.textContent);
    expect(tags[0]).toBe("On hold");
    expect(tags).toContain("Payment due");
    expect(list.getAllByRole("link", { name: /pay by ach|inspect hold/i }).length).toBe(2);
    expect(list.getByRole("link", { name: /pay by ach/i })).toHaveAttribute("href", "/contracts/c1aaaaaa-0000-4000-8000-000000000001/funding");
  });

  it("explains an empty portfolio", async () => {
    mockApi({ ...investor });
    renderApp("/app");
    expect(await screen.findByText(/nothing is committed yet/i)).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /explore startups/i }).length).toBeGreaterThan(0);
  });

  it("refetches when the server says the dashboard changed", async () => {
    const api = mockApi({ ...investor, "GET /dashboards/investor": { body: investorData() } });
    renderApp("/app");
    await screen.findByLabelText("Investor portfolio metrics");
    const before = api.find("GET", "/dashboards/investor").length;
    act(() => FakeSocket.all.find((s) => s.url.includes("/ws/dashboard:"))!.push("dashboard.invalidate", { sections: ["investments"] }));
    await vi.waitFor(() => expect(api.find("GET", "/dashboards/investor").length).toBeGreaterThan(before));
  });
});

const adminUser = (permissions: string[], is_super_admin = false) => ({ "POST /auth/token/refresh": { body: tokens(me({ role: "admin", admin: { is_super_admin, permissions, mfa_enrolled: true } } as never)) } });
const adminContract = (id: string, over: Record<string, unknown> = {}) => contract({ id, status: "ACTIVE", on_hold: false, hold_source: null, ...over });
const auditRow = (seq: number, over: Record<string, unknown> = {}) => ({ seq, ts: "2026-12-05T13:10:00Z", actor_id: null, actor_role: "admin", action: "contract.hold_placed", target_type: "contract", target_id: "c1aaaaaa-0000-4000-8000-000000000001", data: {}, ...over });
const kycCase = (id: string, status: string, days: number) => ({ id, user: { id: "u" + id, full_name: "Meridian Institutional", role: "investor", country: "US", state: null }, status, attempt: 1, id_document_type: null, confidence: null, queued_at: null, created_at: "2026-12-01T00:00:00Z", business_days_waiting: days });

describe("admin dashboard", () => {
  it("builds the operations view from the contracts, verification and audit endpoints", async () => {
    mockApi({
      ...adminUser(["contracts", "kyc", "audit"]),
      "GET /contracts": { body: { results: [adminContract("c1aaaaaa-0000-4000-8000-000000000001", { on_hold: true, hold_source: "admin" }), adminContract("c2"), adminContract("c3", { status: "DISPUTED" })], next_cursor: null } },
      "GET /admin/verifications": { body: { results: [kycCase("k1", "needs_review", 4), kycCase("k2", "auto_passed", 1)], next_cursor: null } },
      "GET /admin/audit": { body: { results: [auditRow(8842), auditRow(8841, { action: "payment.failed", target_type: "payment", target_id: null })], next_cursor: null } },
      "GET /admin/audit/verify": { body: { valid: true, checked: 8842, first_invalid_seq: null } },
    });
    const { container } = renderApp("/app");
    const strip = within(await screen.findByLabelText("Platform operational metrics"));
    expect(await strip.findByText("8,842")).toBeInTheDocument();
    expect(strip.getByText("1 need a human review")).toBeInTheDocument();
    expect(screen.getByText(/audit chain intact \(8,842 events checked\)/i)).toBeInTheDocument();
    const queue = within(screen.getByRole("region", { name: "Operational monitoring queue" }));
    expect(queue.getByText(/contract on hold/i)).toBeInTheDocument();
    expect(queue.getByText(/under dispute/i)).toBeInTheDocument();
    expect(queue.getByText(/waiting 4 business days/i)).toBeInTheDocument();
    const log = within(screen.getByRole("region", { name: "Administrative audit log" }));
    expect(log.getByText("AUD-8842")).toBeInTheDocument();
    expect(log.getByRole("link", { name: "Inspect" })).toHaveAttribute("href", "/contracts/c1aaaaaa-0000-4000-8000-000000000001");
    expect(container.querySelector(".tabular-nums.gap-gutter-lg")).not.toBeNull();
    expect(container.querySelectorAll(".rounded-md.border.bg-surface-card").length).toBeGreaterThanOrEqual(4);
  });

  it("does not request or show sections outside the admin's permissions", async () => {
    const api = mockApi({ ...adminUser(["kyc"]), "GET /admin/verifications": { body: { results: [kycCase("k1", "needs_review", 1)], next_cursor: null } } });
    renderApp("/app");
    expect(await screen.findByText(/does not include the contracts permission/i)).toBeInTheDocument();
    expect(screen.getAllByText(/does not include the audit permission/i).length).toBeGreaterThan(0);
    expect(api.find("GET", "/contracts")).toHaveLength(0);
    expect(api.find("GET", "/admin/audit")).toHaveLength(0);
  });

  it("warns when the audit chain is broken", async () => {
    mockApi({
      ...adminUser([], true),
      "GET /contracts": { body: { results: [], next_cursor: null } },
      "GET /admin/verifications": { body: { results: [], next_cursor: null } },
      "GET /admin/audit": { body: { results: [auditRow(5)], next_cursor: null } },
      "GET /admin/audit/verify": { body: { valid: false, checked: 5, first_invalid_seq: 3 } },
    });
    renderApp("/app");
    expect(await screen.findByText(/audit chain broken at event 3/i)).toBeInTheDocument();
  });
});
