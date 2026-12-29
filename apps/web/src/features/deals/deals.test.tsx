import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { err, me, mockApi, renderApp, resetApp, tokens } from "@/test/utils";
import type { Role } from "@/stores/auth";
import { displayTerm, parseTermInput } from "./terms";

class FakeSocket {
  static all: FakeSocket[] = [];
  static OPEN = 1;
  readyState = 1;
  sent: string[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((m: { data: string }) => void) | null = null;
  onclose: ((e: { code: number }) => void) | null = null;
  constructor(public url: string, public protocols: string[]) {
    FakeSocket.all.push(this);
    queueMicrotask(() => this.onopen?.());
  }
  send(d: string) {
    this.sent.push(d);
  }
  close() {}
  push(type: string, data: Record<string, unknown>) {
    this.onmessage?.({ data: JSON.stringify({ channel: this.url, type, data, ts: "2026-12-07T10:00:00Z" }) });
  }
}

beforeEach(() => {
  vi.unstubAllGlobals();
  FakeSocket.all = [];
  vi.stubGlobal("WebSocket", FakeSocket);
  resetApp();
});

const signedIn = (role: Role = "investor") => ({ "POST /auth/token/refresh": { body: tokens(me({ role })) } });

const deal = (over: Record<string, unknown> = {}) => ({
  id: "d1", status: "open", version: 1, my_party: "investor",
  startup: { id: "s1", name: "LedgerMesh AI", industry: "fintech", stage: "mvp" },
  counterpart: { id: "u2", full_name: "Elena Rostova", party: "founder" },
  last_message: null, unread_count: 0, contract_id: null, created_at: "2026-12-07T10:00:00Z", updated_at: "2026-12-07T10:00:00Z", ...over,
});
const detail = (over: Record<string, unknown> = {}) => ({
  ...deal(), founder: { id: "u2", full_name: "Elena Rostova" }, investor: { id: "u1", full_name: "Marcus Vance" },
  abandoned_by: null, abandoned_reason: null, abandoned_at: null, last_message_seq: 1, my_last_read_seq: 1, ...over,
});
const message = (seq: number, over: Record<string, unknown> = {}) => ({
  id: `m${seq}`, deal_id: "d1", seq, sender_kind: "founder", sender_id: "u2", body: "Happy to talk valuation.", client_id: null, meta: {}, hidden: false, created_at: "2026-12-07T10:00:00Z", ...over,
});
const term = (over: Record<string, unknown> = {}) => ({
  key: "investment_amount", label: "Investment amount", value: 50000000, state: "pending", version: 1, proposed_by: "investor",
  founder_agreed: false, investor_agreed: false, discussion_count: 0, updated_at: "2026-12-07T10:00:00Z", ...over,
});

const room = (extra: Record<string, import("@/test/utils").Handler> = {}) =>
  mockApi({
    ...signedIn(),
    "GET /deals/d1": { body: detail() },
    "GET /deals/d1/messages": { body: { results: [message(1)], latest_seq: 1, has_more_before: false } },
    "POST /deals/d1/read": { status: 204 },
    "GET /deals/d1/terms": { body: { terms: [term()], deal_status: "open", locked: false } },
    "GET /deals/d1/terms/allowed": { body: { mode: "template_only", instrument: null, allowed_term_keys: ["instrument", "investment_amount", "valuation_cap"], source: "default" } },
    "GET /deals/d1/positions": { body: { positions: [], numeric_term_keys: ["investment_amount", "equity_pct"] } },
    "GET /deals/d1/agent/outputs": { body: { results: [], next_cursor: null } },
    "GET /deals/d1/termsheet": { body: { deal_id: "d1", generated_at: "x", currency: "USD", sections: [], completeness_pct: 10, open_required_keys: ["instrument"] } },
    "GET /deals/d1/summary": err(404, "not_found", "Not found."),
    "GET /deals/d1/legal/risk": err(404, "no_risk_report", "None yet."),
    ...extra,
  });

describe("term helpers", () => {
  it("shows money in dollars from minor units, and typed values in plain words", () => {
    expect(displayTerm("investment_amount", 50000000)).toBe("$500,000.00");
    expect(displayTerm("equity_pct", "12.50")).toBe("12.50%");
    expect(displayTerm("board_seat", true)).toBe("Yes");
    expect(displayTerm("instrument", "safe")).toBe("SAFE");
    expect(displayTerm("milestones", [{}, {}])).toBe("2 milestones");
  });
  it("parses input into what the API takes", () => {
    expect(parseTermInput("money", "500,000")).toBe(50000000);
    expect(parseTermInput("pct", "12.5")).toBe("12.5");
    expect(parseTermInput("state", "de")).toBe("DE");
    expect(parseTermInput("int", "30")).toBe(30);
    expect(parseTermInput("money", "abc")).toBeNull();
    expect(parseTermInput("pct", "1.234")).toBeNull();
  });
});

describe("deals pipeline", () => {
  it("shows the empty state for an investor", async () => {
    mockApi({ ...signedIn(), "GET /deals": { body: { results: [], next_cursor: null } } });
    renderApp("/deals");
    expect(await screen.findByRole("heading", { name: /no deals yet/i })).toBeInTheDocument();
    expect(screen.getByText(/start a deal to begin negotiating/i)).toBeInTheDocument();
  });

  it("lists deals with status, unread count and a link to the room or the contract", async () => {
    mockApi({
      ...signedIn(),
      "GET /deals": { body: { results: [deal({ unread_count: 3, last_message: { seq: 2, sender_kind: "founder", preview: "Let's talk cap.", created_at: "2026-12-07T10:00:00Z" } }), deal({ id: "d2", status: "agreed", contract_id: "c9", startup: { id: "s2", name: "Helios", industry: "x", stage: "y" } })], next_cursor: null } },
    });
    renderApp("/deals");
    expect(await screen.findByText("LedgerMesh AI")).toBeInTheDocument();
    expect(screen.getByLabelText("3 unread messages")).toBeInTheDocument();
    expect(screen.getByText("Let's talk cap.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /open deal room/i })).toHaveAttribute("href", "/deals/d1");
    expect(screen.getByRole("link", { name: /open contract/i })).toHaveAttribute("href", "/contracts/c9");
  });
});

describe("header search", () => {
  it("opens the deals list filtered by what was typed on the home screen", async () => {
    mockApi({
      ...signedIn("founder"),
      "GET /deals": { body: { results: [deal(), deal({ id: "d2", startup: { id: "s2", name: "Helios", industry: "x", stage: "y" } })], next_cursor: null } },
    });
    const user = userEvent.setup();
    const { router } = renderApp("/app");
    await user.type(await screen.findByRole("searchbox", { name: "Search deals" }), "helios{Enter}");
    expect(router.state.location.pathname + router.state.location.search).toBe("/deals?q=helios");
    expect(await screen.findByText(/1 deal matching/i)).toBeInTheDocument();
    expect(screen.getByText("Helios")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /clear search/i }));
    expect(await screen.findByText("LedgerMesh AI")).toBeInTheDocument();
  });

  it("suggests matching deals while typing and links straight to the room", async () => {
    mockApi({
      ...signedIn("founder"),
      "GET /deals": { body: { results: [deal(), deal({ id: "d2", startup: { id: "s2", name: "Helios", industry: "x", stage: "y" } })], next_cursor: null } },
    });
    const user = userEvent.setup();
    renderApp("/app");
    await user.type(await screen.findByRole("searchbox", { name: "Search deals" }), "heli");
    const list = await screen.findByRole("listbox", { name: /search results/i });
    expect(within(list).getByRole("link", { name: /helios/i })).toHaveAttribute("href", "/deals/d2");
    expect(within(list).queryByText("LedgerMesh AI")).toBeNull();
    expect(within(list).getByRole("link", { name: /see all deals matching/i })).toHaveAttribute("href", "/deals?q=heli");
  });

  it("says so when no deal matches what was typed", async () => {
    mockApi({ ...signedIn("founder"), "GET /deals": { body: { results: [deal()], next_cursor: null } } });
    const user = userEvent.setup();
    renderApp("/app");
    await user.type(await screen.findByRole("searchbox", { name: "Search deals" }), "zzz");
    expect(await screen.findByText(/no deals match/i)).toBeInTheDocument();
  });

  it("is not shown on other pages, where the header names the page", async () => {
    mockApi({ ...signedIn(), "GET /deals": { body: { results: [], next_cursor: null } } });
    renderApp("/deals");
    await screen.findByText(/no deals yet/i);
    expect(screen.queryByRole("searchbox")).toBeNull();
  });
});

describe("start a deal", () => {
  it("lets an investor open a deal from the pitch page and goes to the room", async () => {
    const api = mockApi({
      ...signedIn(),
      "GET /startups/s1/public": { body: { startup: { id: "s1", name: "LedgerMesh AI", slug: "ledgermesh-ai", tagline: "", industry: "fintech", stage: "mvp", status: "published", funding_ask_minor: null, currency: "USD", equity_offered_pct: null, published_at: null, live_demo_url: null, owner: { display_name: "Elena" } }, pitch: { steps: [] }, documents: [], ai_analysis: null, poc_url: null, preview: false, ai_generated: true } },
      "POST /deals": { status: 201, body: detail() },
      "GET /deals/d1": { body: detail() },
      "GET /deals/d1/messages": { body: { results: [], latest_seq: 0, has_more_before: false } },
      "GET /deals/d1/terms": { body: { terms: [], deal_status: "open", locked: false } },
      "GET /deals/d1/terms/allowed": { body: { mode: "template_only", instrument: null, allowed_term_keys: [], source: "default" } },
      "GET /deals/d1/positions": { body: { positions: [], numeric_term_keys: [] } },
      "GET /deals/d1/agent/outputs": { body: { results: [], next_cursor: null } },
      "GET /deals/d1/termsheet": { body: { deal_id: "d1", generated_at: "x", currency: "USD", sections: [], completeness_pct: 0, open_required_keys: [] } },
      "GET /deals/d1/summary": err(404, "not_found", "Not found."),
    });
    renderApp("/pitch/s1");
    await userEvent.click(await screen.findByRole("button", { name: /start chat/i }));
    expect(await screen.findByRole("heading", { name: /deal room/i })).toBeInTheDocument();
    expect(api.find("POST", "/deals")[0]!.body).toEqual({ startup_id: "s1" });
  });
});

describe("deal room summary request", () => {
  it("does not ask for a summary the deal does not have (no 404 in the console)", async () => {
    const api = room({ "GET /deals/d1": { body: detail({ has_summary: false }) } });
    renderApp("/deals/d1");
    expect(await screen.findByRole("button", { name: /generate term sheet & summary/i })).toBeInTheDocument();
    expect(api.find("GET", "/deals/d1/summary")).toHaveLength(0);
  });
});

describe("deal room", () => {
  it("shows the chat conversation, hides removed investment terms and private limits, and marks chat as read", async () => {
    const api = room();
    renderApp("/deals/d1");
    expect(await screen.findByText("Happy to talk valuation.")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /investment terms/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: /private limits/i })).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: /ai advisory/i })).toBeInTheDocument();
    await waitFor(() => expect(api.find("POST", "/deals/d1/read")).toHaveLength(0)); // already read up to seq 1
    expect(FakeSocket.all.map((s) => s.url)).toEqual(expect.arrayContaining([expect.stringContaining("/ws/room:d1"), expect.stringContaining("/ws/room:d1:party:investor")]));
    expect(FakeSocket.all[0]!.protocols).toEqual(["bearer", "access-1"]);
  });

  it("sends a message with a client id and shows it", async () => {
    const api = room({ "POST /deals/d1/messages": ({ body }) => ({ status: 201, body: message(2, { sender_kind: "investor", sender_id: "u1", body: body.body, client_id: body.client_id }) }) });
    renderApp("/deals/d1");
    await screen.findByText("Happy to talk valuation.");
    await userEvent.type(screen.getByLabelText(/message to elena/i), "Can we do a $18M cap?");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Can we do a $18M cap?")).toBeInTheDocument();
    const sent = api.find("POST", "/deals/d1/messages")[0]!.body;
    expect(sent.body).toBe("Can we do a $18M cap?");
    expect(typeof sent.client_id).toBe("string");
  });

  it("adds messages and typing from the socket, and acknowledges new messages as read", async () => {
    const api = room();
    renderApp("/deals/d1");
    await screen.findByText("Happy to talk valuation.");
    const shared = FakeSocket.all.find((s) => s.url.endsWith("/ws/room:d1"))!;
    act(() => {
      shared.push("message.new", { message: message(2, { body: "How about a 20% discount?" }) });
      shared.push("typing", { party: "founder" });
    });
    expect(await screen.findByText("How about a 20% discount?")).toBeInTheDocument();
    expect(screen.getByText(/elena rostova is typing/i)).toBeInTheDocument();
    await waitFor(() => expect(api.find("POST", "/deals/d1/read").map((c) => c.body.seq)).toContain(2));
  });

  it("shows the agent's answer with the AI label and puts a used suggestion in the chat box", async () => {
    room({
      "GET /deals/d1/agent/outputs": { body: { results: [{ id: "o1", run_id: "r1", kind: "suggestion", content: { text: "Could we talk through the milestone dates?", rationale: "Milestones are open." }, status: "shown", ai_generated: true, ai_model: "m", ai_prompt_version: "v", advisory_scope: "information_only", created_at: "2026-12-07T10:00:00Z", used_at: null }], next_cursor: null } },
      "POST /deals/d1/agent/outputs/o1/use": { body: { id: "o1", status: "used", text: "Could we talk through the milestone dates?" } },
    });
    renderApp("/deals/d1");
    expect(await screen.findByText(/AI-generated/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /use in chat/i }));
    await waitFor(() => expect(screen.getByLabelText(/message to elena/i)).toHaveValue("Could we talk through the milestone dates?"));
  });

  it("generates term sheet and summary from chat context and links finalized summary to Contracts", async () => {
    const confirmedSummary = {
      id: "sum1", deal_id: "d1", version: 1, status: "confirmed", terms: { investment_amount: 50000000 }, term_sources: {}, unconfirmed_terms: [], conflicts: [],
      fees: null, fee_rates: {}, founder_confirmed: true, investor_confirmed: true, my_confirmed: true, review_status: "complete",
      review_findings: [], ai_generated: true, ai_filled_keys: ["investment_amount"], created_by_party: "investor", superseded_reason: null, created_at: "x",
    };
    let created = false;
    const api = room({
      "GET /deals/d1": () => ({ body: detail({ contract_id: created ? "c1" : null, has_summary: created }) }),
      "GET /deals/d1/summary": () => (created ? { body: confirmedSummary } : err(404, "not_found", "Not found.")),
      "POST /deals/d1/summary": () => {
        created = true;
        return { status: 201, body: confirmedSummary };
      },
    });
    renderApp("/deals/d1");
    await userEvent.click(await screen.findByRole("button", { name: /generate term sheet & summary/i }));
    await waitFor(() => expect(api.find("POST", "/deals/d1/summary")).toHaveLength(1));
    expect(await screen.findByRole("link", { name: /move to contract/i })).toHaveAttribute("href", "/contracts/c1");
  });

  it("reviews a summary: blocking findings stop confirmation; confirming sends the version", async () => {
    const summary = (over: Record<string, unknown> = {}) => ({
      id: "sum1", deal_id: "d1", version: 2, status: "draft", terms: { investment_amount: 50000000 }, term_sources: {}, unconfirmed_terms: [], conflicts: [],
      fees: null, fee_rates: {}, founder_confirmed: false, investor_confirmed: false, my_confirmed: false, review_status: "complete",
      review_findings: [], ai_generated: false, ai_filled_keys: [], created_by_party: "founder", superseded_reason: null, created_at: "x", ...over,
    });
    let confirmed = false;
    const api = room({
      "GET /deals/d1/summary": () => ({ body: confirmed ? summary({ my_confirmed: true, investor_confirmed: true }) : summary() }),
      "POST /deals/d1/summary/2/confirm": () => {
        confirmed = true;
        return { body: summary({ my_confirmed: true, investor_confirmed: true }) };
      },
    });
    renderApp("/deals/d1");
    await userEvent.click(await screen.findByRole("button", { name: /confirm final terms/i }));
    await waitFor(() => expect(api.find("POST", "/deals/d1/summary/2/confirm")).toHaveLength(1));
    expect(await screen.findByText(/you: confirmed/i)).toBeInTheDocument();
  });

  it("disables confirmation while a blocking finding is open", async () => {
    room({
      "GET /deals/d1/summary": {
        body: {
          id: "sum1", deal_id: "d1", version: 1, status: "draft", terms: {}, term_sources: {}, unconfirmed_terms: [], conflicts: [], fees: null, fee_rates: {},
          founder_confirmed: false, investor_confirmed: false, my_confirmed: false, review_status: "complete", ai_generated: false, ai_filled_keys: [],
          review_findings: [{ id: "sum-1", source: "deterministic", severity: "high", message: "Milestones do not add up to the investment.", term_keys: ["milestones"], blocking: true, ai_generated: false }],
          created_by_party: "founder", superseded_reason: null, created_at: "x",
        },
      },
    });
    renderApp("/deals/d1");
    expect(await screen.findByText(/milestones do not add up/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /confirm final terms/i })).toBeDisabled();
  });

  it("makes an abandoned deal read-only", async () => {
    room({
      "GET /deals/d1": { body: detail({ status: "abandoned", abandoned_by: "founder", abandoned_reason: "We chose another investor." }) },
      "GET /deals/d1/terms": { body: { terms: [term()], deal_status: "abandoned", locked: true } },
    });
    renderApp("/deals/d1");
    expect(await screen.findByText(/abandoned by the founder/i)).toBeInTheDocument();
    expect(screen.getByText(/conversation is read-only/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Agree" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /abandon deal/i })).not.toBeInTheDocument();
  });

  it("shows a not-found state for a deal that is not yours", async () => {
    mockApi({ ...signedIn(), "GET /deals/zz": err(404, "not_found", "Not found.") });
    renderApp("/deals/zz");
    expect(await screen.findByText(/did not load|not found/i)).toBeInTheDocument();
  });

  it("auto-calculates proportional equity ($500 / $50,000 * 10% = 0.1%) and allows custom equity override", async () => {
    const api = room({
      "GET /deals/d1/offers": {
        body: {
          offers: [],
          startup_terms: { funding_ask_minor: 5_000_000, equity_offered_pct: "10.00", currency: "USD" },
          deal_status: "open",
          locked: false,
        },
      },
      "POST /deals/d1/offers": {
        status: 201,
        body: {
          offer: {
            id: "off1",
            deal_id: "d1",
            version: 1,
            proposed_by: "investor",
            investment_amount_minor: 50_000,
            currency: "USD",
            auto_calculated_equity_pct: "0.1",
            equity_pct: "0.1",
            is_custom_equity: false,
            note: "",
            status: "pending",
            responded_by: null,
            responded_at: null,
            rejection_reason: "",
            created_at: "2026-12-16T10:00:00Z",
          },
        },
      },
    });
    renderApp("/deals/d1");
    await userEvent.click(await screen.findByRole("button", { name: /^send offer$/i }));
    await userEvent.type(screen.getByLabelText(/investment amount \(usd\)/i), "500");
    expect(screen.getByTestId("auto-calculated-equity")).toHaveTextContent("0.1%");
    await userEvent.click(screen.getByRole("button", { name: /submit investment offer/i }));
    await waitFor(() =>
      expect(api.find("POST", "/deals/d1/offers")[0]!.body).toEqual({
        investment_amount_minor: 50_000,
        equity_pct: null,
        note: "",
      }),
    );
  });

  it("renders Start Chat and Send Offer below Published on pitch page and sends proportional direct offer", async () => {
    const api = mockApi({
      ...signedIn("investor"),
      "GET /startups/s1/public": {
        body: {
          preview: false,
          startup: {
            id: "s1",
            name: "PlumbLine",
            tagline: "Book and pay vetted plumbers in minutes",
            industry: "saas",
            stage: "mvp",
            status: "published",
            funding_ask_minor: 10_000_000,
            equity_offered_pct: "10",
            currency: "USD",
            published_at: "2026-12-12T10:00:00Z",
            owner: { id: "u2", display_name: "Dana W.", links: {} },
          },
          pitch: { steps: [] },
          documents: [],
          poc_url: null,
        },
      },
      "POST /deals": { body: detail({ startup: { id: "s1", name: "PlumbLine", industry: "saas", stage: "mvp" } }) },
      "POST /deals/d1/offers": {
        status: 201,
        body: {
          offer: {
            id: "off1",
            deal_id: "d1",
            version: 1,
            proposed_by: "investor",
            investment_amount_minor: 5_000_000,
            currency: "USD",
            auto_calculated_equity_pct: "5",
            equity_pct: "5",
            is_custom_equity: false,
            note: "",
            status: "pending",
            responded_by: null,
            responded_at: null,
            rejection_reason: "",
            created_at: "2026-12-16T10:00:00Z",
          },
        },
      },
    });
    renderApp("/pitch/s1");
    const header = (await screen.findByRole("heading", { name: "PlumbLine" })).closest("header")!;
    expect(within(header).queryByText("Published")).not.toBeInTheDocument();
    expect(within(header).getByText(/Published December 12, 2026/i)).toBeInTheDocument();
    expect(within(header).getByRole("button", { name: /start chat/i })).toBeInTheDocument();
    const sendOfferBtn = within(header).getByRole("button", { name: /send offer/i });
    await userEvent.click(sendOfferBtn);

    const dialog = await screen.findByRole("dialog", { name: /send offer/i });
    await userEvent.type(within(dialog).getByLabelText(/investment amount \(usd\)/i), "50000");
    expect(within(dialog).getByTestId("auto-calculated-equity")).toHaveTextContent("5%");
    await userEvent.click(within(dialog).getByRole("button", { name: /^send offer$/i }));

    await waitFor(() => expect(api.find("POST", "/deals")).toHaveLength(1));
    await waitFor(() =>
      expect(api.find("POST", "/deals/d1/offers")[0]!.body).toEqual({
        investment_amount_minor: 5_000_000,
        equity_pct: null,
        note: "",
      }),
    );
    expect(await screen.findByText(/your offer has been sent/i)).toBeInTheDocument();
  });
});
