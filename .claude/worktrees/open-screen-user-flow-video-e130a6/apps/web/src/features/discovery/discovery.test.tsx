import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { err, me, mockApi, renderApp, resetApp, tokens } from "@/test/utils";
import type { Role } from "@/stores/auth";

beforeEach(() => {
  vi.unstubAllGlobals();
  resetApp();
});

const signedIn = (role: Role = "investor") => ({ "POST /auth/token/refresh": { body: tokens(me({ role })) } });

const card = (over: Record<string, unknown> = {}) => ({
  startup_id: "s1", name: "PayGrid", tagline: "Instant B2B treasury rails", industry: "fintech", stage: "mvp", funding_ask_minor: 1000000000, currency: "USD", equity_offered_pct: "10.00",
  score: 90, match_pct: 90, has_live_poc: true, published_at: "2026-12-01T12:00:00Z", ...over,
});
const meta = (over: Record<string, unknown> = {}) => ({
  disclaimer: "Match % reflects your stated preferences only. It is not investment advice.", advisory_scope: "information_only", ai_generated: false,
  profile_completeness_pct: 100, profile_complete: true, scores_refreshing: false, accreditation_status: "none", ...over,
});
const feed = (results: unknown[], m: Record<string, unknown> = {}, next: string | null = null) => ({ body: { results, next_cursor: next, meta: meta(m) } });
const prefs = (over: Record<string, unknown> = {}) => ({
  industries: ["fintech"], stages: ["mvp"], ticket_min_minor: 2500000, ticket_max_minor: 25000000, currency: "USD", risk_appetite: "medium", profile_completeness_pct: 85, profile_complete: false, missing_fields: [], ...over,
});

describe("startup discovery", () => {
  it("lists ranked startups with match, ask and a link to the pitch", async () => {
    mockApi({ ...signedIn(), "GET /matching/feed": feed([card(), card({ startup_id: "s2", name: "Helios", match_pct: 61, has_live_poc: false, industry: "cleantech", equity_offered_pct: null, funding_ask_minor: null })]) });
    renderApp("/discover");
    expect(await screen.findByRole("heading", { name: "PayGrid" })).toBeInTheDocument();
    expect(screen.getByLabelText("90 percent match")).toBeInTheDocument();
    expect(screen.getByText("Live demo")).toBeInTheDocument();
    expect(screen.getByText("$10,000,000.00")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /view startup and pitch/i })[0]).toHaveAttribute("href", "/pitch/s1");
    expect(screen.getByText(/match % reflects your stated preferences/i)).toBeInTheDocument();
    expect(screen.getAllByText("Not set").length).toBeGreaterThanOrEqual(1);
  });

  it("filters by text, stage and industry, and can clear the filters", async () => {
    mockApi({ ...signedIn(), "GET /matching/feed": feed([card(), card({ startup_id: "s2", name: "Helios", industry: "cleantech", stage: "growth" })]) });
    const user = userEvent.setup();
    renderApp("/discover");
    await screen.findByRole("heading", { name: "PayGrid" });
    await user.type(screen.getByRole("searchbox", { name: "Search startups" }), "helios");
    expect(screen.queryByRole("heading", { name: "PayGrid" })).toBeNull();
    expect(screen.getByText(/1 startup match your filters/i)).toBeInTheDocument();
    await user.clear(screen.getByRole("searchbox", { name: "Search startups" }));
    await user.selectOptions(screen.getByLabelText("Stage"), "mvp");
    expect(screen.queryByRole("heading", { name: "Helios" })).toBeNull();
    await user.selectOptions(screen.getByLabelText("Industry"), "cleantech");
    expect(await screen.findByText(/no startups match your filters/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /clear filters/i }));
    expect(await screen.findByRole("heading", { name: "PayGrid" })).toBeInTheDocument();
  });

  it("asks the server to include startups already in talks when the box is unticked", async () => {
    const api = mockApi({ ...signedIn(), "GET /matching/feed": feed([card()]) });
    const user = userEvent.setup();
    renderApp("/discover");
    await screen.findByRole("heading", { name: "PayGrid" });
    expect(api.find("GET", "/matching/feed")[0]!.search.get("exclude_engaged")).toBe("true");
    await user.click(screen.getByRole("checkbox", { name: /hide startups i am already talking to/i }));
    await waitFor(() => expect(api.find("GET", "/matching/feed").some((c) => c.search.get("exclude_engaged") === "false")).toBe(true));
  });

  it("explains an empty feed and an incomplete profile, and tells the investor scores are updating", async () => {
    mockApi({ ...signedIn(), "GET /matching/feed": feed([], { scores_refreshing: true, profile_complete: false, profile_completeness_pct: 40 }) });
    renderApp("/discover");
    expect(await screen.findByRole("heading", { name: /no startups to show yet/i })).toBeInTheDocument();
    expect(screen.getByText(/updating your matches/i)).toBeInTheDocument();
    expect(screen.getByText(/your profile is 40% complete/i)).toBeInTheDocument();
  });

  it("offers to load more when there is another page", async () => {
    mockApi({ ...signedIn(), "GET /matching/feed": feed([card()], {}, "c2") });
    renderApp("/discover");
    expect(await screen.findByRole("button", { name: /load more/i })).toBeInTheDocument();
  });

  it("shows an error with a retry", async () => {
    mockApi({ ...signedIn(), "GET /matching/feed": err(500, "internal_error", "boom") });
    renderApp("/discover");
    expect(await screen.findByRole("button", { name: /try again/i })).toBeInTheDocument();
  });

  it("is investor only", async () => {
    mockApi({ ...signedIn("founder"), "GET /matching/feed": feed([]) });
    renderApp("/discover");
    expect(await screen.findByRole("heading", { name: /don.t have access|not allowed|forbidden|403/i })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /startup discovery/i })).toBeNull();
  });
});

describe("matching preferences", () => {
  it("saves the whole preference set and re-ranks the feed", async () => {
    const api = mockApi({
      ...signedIn(),
      "GET /matching/feed": feed([card()]),
      "GET /matching/preferences": { body: prefs() },
      "PUT /matching/preferences": { body: prefs({ industries: ["fintech", "saas"], profile_complete: true }) },
    });
    const user = userEvent.setup();
    renderApp("/discover");
    await user.click(await screen.findByRole("button", { name: /^preferences$/i }));
    const form = within(await screen.findByRole("form", { name: /matching preferences/i }));
    await user.click(form.getByRole("button", { name: /saas/i }));
    await user.click(form.getByRole("button", { name: /save preferences/i }));
    await waitFor(() => expect(api.find("PUT", "/matching/preferences")).toHaveLength(1));
    expect(api.find("PUT", "/matching/preferences")[0]!.body).toEqual({ industries: ["fintech", "saas"], stages: ["mvp"], ticket_min_minor: 2500000, ticket_max_minor: 25000000, currency: "USD", risk_appetite: "medium" });
    await waitFor(() => expect(screen.queryByRole("form", { name: /matching preferences/i })).toBeNull());
    expect(api.find("GET", "/matching/feed").length).toBeGreaterThanOrEqual(2);
  });

  it("rejects a maximum below the minimum before calling the server", async () => {
    const api = mockApi({ ...signedIn(), "GET /matching/feed": feed([card()]), "GET /matching/preferences": { body: prefs() } });
    const user = userEvent.setup();
    renderApp("/discover");
    await user.click(await screen.findByRole("button", { name: /^preferences$/i }));
    const max = await screen.findByLabelText(/largest cheque/i);
    await user.clear(max);
    await user.type(max, "1000");
    await user.click(screen.getByRole("button", { name: /save preferences/i }));
    expect(await screen.findByText(/maximum must be at least the minimum/i)).toBeInTheDocument();
    expect(api.find("PUT", "/matching/preferences")).toHaveLength(0);
  });
});

describe("header search for investors", () => {
  it("opens discovery with the typed text", async () => {
    mockApi({ ...signedIn(), "GET /matching/feed": feed([card(), card({ startup_id: "s2", name: "Helios" })]) });
    const user = userEvent.setup();
    const { router } = renderApp("/app");
    await user.type(await screen.findByRole("searchbox", { name: "Search startups" }), "helios{Enter}");
    expect(router.state.location.pathname + router.state.location.search).toBe("/discover?q=helios");
    expect(await screen.findByRole("heading", { name: "Helios" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "PayGrid" })).toBeNull();
  });
});
