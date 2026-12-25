import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { err, me, mockApi, renderApp, resetApp, tokens } from "@/test/utils";
import type { Role } from "@/stores/auth";
import { formatUsd, minorToInput, normalizePct, parseUsdToMinor } from "./money";

beforeEach(() => {
  vi.unstubAllGlobals();
  resetApp();
});

const signedIn = (role: Role = "founder") => ({ "POST /auth/token/refresh": { body: tokens(me({ role })) } });

const startup = (over: Record<string, unknown> = {}) => ({
  id: "s1", name: "LedgerMesh AI", slug: "ledgermesh-ai", tagline: "Treasury reconciliation", industry: "fintech", stage: "mvp", status: "pitching",
  funding_ask_minor: null, currency: "USD", equity_offered_pct: null, live_demo_url: null, moderation_state: "visible", published_at: null, version: 3,
  created_at: "2026-12-01T10:00:00Z", updated_at: "2026-12-01T10:00:00Z", is_owner: true, progress_pct: 22, next_action: "continue_pitch",
  issuer: { legal_entity_name: null, entity_state: null, ein_masked: null, ein_last4_set: false }, form_d: null, ...over,
});

const step = (key: string, title: string, status: string, over: Record<string, unknown> = {}) => ({ key, title, status, followups: 0, forced: false, can_force_complete: false, ...over });
const session = (over: Record<string, unknown> = {}) => ({
  startup_id: "s1",
  steps: [step("problem", "Problem", "completed"), step("solution", "Solution", "current"), step("target_users", "Target users", "pending")],
  answers: { problem: { text: "Treasury teams reconcile by hand.", structured: { statement: "x" } } },
  transcript: [
    { role: "founder", content: "Treasury teams reconcile by hand.", step: "problem", ts: "2026-12-01T10:01:00Z" },
    { role: "assistant", content: "What does your product do?", step: "solution", ts: "2026-12-01T10:02:00Z" },
  ],
  progress_pct: 22, current_step: "solution", completed_at: null, ai_generated: true, ...over,
});

describe("money helpers", () => {
  it("parses dollars to integer cents without floats", () => {
    expect(parseUsdToMinor("8,000,000")).toBe(800000000);
    expect(parseUsdToMinor("$750000.5")).toBe(75000050);
    expect(parseUsdToMinor("0.07")).toBe(7);
    expect(parseUsdToMinor("19.99")).toBe(1999);
    for (const bad of ["", "0", "-5", "1.234", "abc", "1e6"]) expect(parseUsdToMinor(bad)).toBeNull();
  });
  it("formats and round-trips", () => {
    expect(formatUsd(800000000)).toBe("$8,000,000.00");
    expect(formatUsd(null)).toBe("Not set");
    expect(minorToInput(75000050)).toBe("750000.50");
  });
  it("normalizes equity percentages to (0, 100]", () => {
    expect(normalizePct("10")).toBe("10.00");
    expect(normalizePct("12.5%")).toBe("12.50");
    expect(normalizePct("100")).toBe("100.00");
    for (const bad of ["0", "101", "-1", "10.555", "x"]) expect(normalizePct(bad)).toBeNull();
  });
});

describe("startups list", () => {
  it("shows the empty state with a create link", async () => {
    mockApi({ ...signedIn(), "GET /startups": { body: { results: [], next_cursor: null } } });
    renderApp("/startups");
    expect(await screen.findByRole("heading", { name: /no startups yet/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /create your first startup/i })).toHaveAttribute("href", "/startups/new");
  });

  it("lists startups with progress and the next action", async () => {
    mockApi({ ...signedIn(), "GET /startups": { body: { results: [startup(), startup({ id: "s2", name: "Other", next_action: "review_documents", status: "ready", progress_pct: 100 })], next_cursor: null } } });
    renderApp("/startups");
    expect(await screen.findByRole("link", { name: "LedgerMesh AI" })).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: /ledgermesh ai pitch progress/i })).toHaveAttribute("aria-valuenow", "22");
    expect(screen.getByRole("link", { name: /continue pitch/i })).toHaveAttribute("href", "/startups/s1/pitch");
    expect(screen.getByRole("link", { name: /review documents/i })).toHaveAttribute("href", "/startups/s2/documents");
  });

  it("is founder-only", async () => {
    mockApi(signedIn("investor"));
    renderApp("/startups");
    expect(await screen.findByRole("heading", { name: /don.t have access|not allowed|forbidden|403/i })).toBeInTheDocument();
  });
});

describe("create startup", () => {
  it("validates, posts, then opens the pitch builder", async () => {
    const user = userEvent.setup();
    const api = mockApi({
      ...signedIn(),
      "POST /startups": { status: 201, body: startup() },
      "GET /startups/s1": { body: startup() },
      "GET /startups/s1/pitch": { body: session() },
    });
    renderApp("/startups/new");
    await user.click(await screen.findByRole("button", { name: /create startup/i }));
    expect(await screen.findByText(/enter your startup.s name/i)).toBeInTheDocument();
    expect(api.calls.some((c) => c.method === "POST" && c.path === "/startups")).toBe(false);

    await user.type(screen.getByLabelText(/startup name/i), "LedgerMesh AI");
    await user.selectOptions(screen.getByLabelText(/industry/i), "fintech");
    await user.selectOptions(screen.getByLabelText(/stage/i), "mvp");
    await user.click(screen.getByRole("button", { name: /create startup/i }));

    expect(await screen.findByRole("heading", { name: /step 2 of 3: solution/i })).toBeInTheDocument();
    const post = api.calls.find((c) => c.method === "POST" && c.path === "/startups")!;
    expect(post.body).toEqual({ name: "LedgerMesh AI", industry: "fintech", stage: "mvp" });
  });
});

describe("pitch builder", () => {
  const base = { ...signedIn(), "GET /startups/s1": { body: startup() }, "GET /startups/s1/pitch": { body: session() } };

  it("sends the answer for the current step and shows the AI reply", async () => {
    const user = userEvent.setup();
    let sent: Record<string, unknown> = {};
    mockApi({
      ...base,
      "POST /startups/s1/pitch": ({ body }) => {
        sent = body;
        return { body: { step: "solution", reply: "Who are your competitors?", step_status: "current", sufficient: false, structured_answer: null, progress_pct: 22, next_step: "solution", followups: 1, can_force_complete: false } };
      },
    });
    renderApp("/startups/s1/pitch");
    await user.type(await screen.findByLabelText(/your answer/i), "A reconciliation engine");
    await user.click(screen.getByRole("button", { name: /^send$/i }));
    await waitFor(() => expect(sent).toEqual({ message: "A reconciliation engine", step: "solution" }));
  });

  it("keeps the typed message and explains when the AI is unavailable", async () => {
    const user = userEvent.setup();
    mockApi({ ...base, "POST /startups/s1/pitch": err(503, "ai_unavailable", "x") });
    renderApp("/startups/s1/pitch");
    await user.type(await screen.findByLabelText(/your answer/i), "My answer");
    await user.click(screen.getByRole("button", { name: /^send$/i }));
    expect(await screen.findByText(/assistant is unavailable/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/your answer/i)).toHaveValue("My answer");
  });

  it("explains a paused AI budget with the date", async () => {
    const user = userEvent.setup();
    mockApi({ ...base, "POST /startups/s1/pitch": err(503, "ai_paused", "x", { until: "2027-01-01T00:00:00Z" }) });
    renderApp("/startups/s1/pitch");
    await user.type(await screen.findByLabelText(/your answer/i), "Hi");
    await user.click(screen.getByRole("button", { name: /^send$/i }));
    expect(await screen.findByText(/ai features are paused until/i)).toBeInTheDocument();
  });

  it("offers Skip only when the backend allows it", async () => {
    const user = userEvent.setup();
    const s = session({ steps: [step("problem", "Problem", "completed"), step("solution", "Solution", "current", { followups: 2, can_force_complete: true })] });
    const api = mockApi({ ...signedIn(), "GET /startups/s1": { body: startup() }, "GET /startups/s1/pitch": { body: s }, "POST /startups/s1/pitch/steps/solution/force-complete": { body: session() } });
    renderApp("/startups/s1/pitch");
    await user.click(await screen.findByRole("button", { name: /skip this step/i }));
    await waitFor(() => expect(api.calls.some((c) => c.path.endsWith("/force-complete"))).toBe(true));
  });

  it("hides Skip before two follow-ups", async () => {
    mockApi(base);
    renderApp("/startups/s1/pitch");
    await screen.findByLabelText(/your answer/i);
    expect(screen.queryByRole("button", { name: /skip this step/i })).not.toBeInTheDocument();
  });

  it("edits the funding ask as integer cents in USD", async () => {
    const user = userEvent.setup();
    const s = session({
      steps: [step("funding_ask", "Funding ask", "completed"), step("equity_offered", "Equity offered", "current")],
      answers: { funding_ask: { text: "x", structured: { amount_minor: 75000000, currency: "USD", use_of_funds: [{ item: "Eng", pct: "100.00" }], gaps: [] } } },
      transcript: [], current_step: "equity_offered",
    });
    let body: Record<string, unknown> = {};
    mockApi({ ...signedIn(), "GET /startups/s1": { body: startup() }, "GET /startups/s1/pitch": { body: s }, "PATCH /startups/s1/pitch/steps/funding_ask": (r) => ((body = r.body), { body: s }) });
    renderApp("/startups/s1/pitch");
    await user.click(await screen.findByRole("button", { name: /funding ask/i }));
    await user.click(await screen.findByRole("button", { name: /edit answer/i }));
    const field = screen.getByLabelText(/amount to raise/i);
    expect(field).toHaveValue("750000.00");
    await user.clear(field);
    await user.type(field, "1,250,000.50");
    await user.click(screen.getByRole("button", { name: /save change/i }));
    await waitFor(() => expect(body).toEqual({ structured: { amount_minor: 125000050, currency: "USD", use_of_funds: [{ item: "Eng", pct: "100.00" }], gaps: [] } }));
  });
});

describe("documents and publish", () => {
  const kinds = (ready: boolean) => Object.fromEntries(["feasibility", "deck", "proposal", "summary"].map((k) => [k, { latest: ready ? { id: `a-${k}`, version: 1, status: "ready", context_version: 1, format: "pdf", stale: false, ai_generated: true, ai_model: "m", created_at: "2026-12-02T10:00:00Z", quality: { status: "passed" } } : null, history: [] }]));
  const view = (ready: boolean, generating = false) => ({ kinds: kinds(ready), context_version: 1, generating, all_ready: ready });

  it("blocks generation until the pitch is complete", async () => {
    mockApi({ ...signedIn(), "GET /startups/s1": { body: startup({ progress_pct: 40 }) }, "GET /startups/s1/artifacts": { body: view(false) } });
    renderApp("/startups/s1/documents");
    expect(await screen.findByText(/finish your pitch first/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /generate all documents/i })).toBeDisabled();
  });

  it("requests a short-lived download link on click", async () => {
    const user = userEvent.setup();
    const open = vi.fn();
    vi.stubGlobal("open", open);
    mockApi({ ...signedIn(), "GET /startups/s1": { body: startup({ progress_pct: 100, status: "ready" }) }, "GET /startups/s1/artifacts": { body: view(true) }, "GET /artifacts/a-deck/download": { body: { url: "https://files.example/deck.pptx", expires_at: "2026-12-06T10:00:00Z" } } });
    renderApp("/startups/s1/documents");
    const buttons = await screen.findAllByRole("button", { name: /download v1/i });
    await user.click(buttons[1]!);
    await waitFor(() => expect(open).toHaveBeenCalledWith("https://files.example/deck.pptx", "_blank", "noopener"));
  });

  it("lists exactly what is missing when publish is refused", async () => {
    const user = userEvent.setup();
    mockApi({
      ...signedIn(),
      "GET /startups/s1": { body: startup({ progress_pct: 100, status: "ready" }) },
      "GET /startups/s1/public": { body: { startup: { id: "s1", name: "LedgerMesh AI", slug: "l", tagline: "T", industry: "fintech", stage: "mvp", status: "ready", funding_ask_minor: null, currency: "USD", equity_offered_pct: null, published_at: null, live_demo_url: null, owner: { display_name: "Elena R." } }, pitch: { steps: [] }, documents: [], ai_analysis: null, poc_url: null, preview: true, ai_generated: true } },
      "GET /startups/s1/artifacts": { body: view(true) },
      "POST /startups/s1/publish": err(409, "not_ready_to_publish", "x", { missing: ["issuer_missing", "flagged_unreviewed"] }),
    });
    renderApp("/startups/s1/view");
    await user.click(await screen.findByRole("button", { name: /publish startup/i }));
    expect(await screen.findByText(/add the legal entity, state and ein/i)).toBeInTheDocument();
    expect(screen.getByText(/was flagged for review/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/i reviewed the flagged documents/i)).toBeInTheDocument();
  });

  it("publishes and sends reviewed_flagged", async () => {
    const user = userEvent.setup();
    let body: Record<string, unknown> = {};
    mockApi({
      ...signedIn(),
      "GET /startups/s1": { body: startup({ progress_pct: 100, status: "ready" }) },
      "GET /startups/s1/public": { body: { startup: { id: "s1", name: "LedgerMesh AI", slug: "l", tagline: "T", industry: "fintech", stage: "mvp", status: "ready", funding_ask_minor: null, currency: "USD", equity_offered_pct: null, published_at: null, live_demo_url: null, owner: { display_name: "Elena R." } }, pitch: { steps: [] }, documents: [], ai_analysis: null, poc_url: null, preview: true, ai_generated: true } },
      "GET /startups/s1/artifacts": { body: view(true) },
      "POST /startups/s1/publish": (r) => ((body = r.body), { body: startup({ status: "published" }) }),
    });
    renderApp("/startups/s1/view");
    await user.click(await screen.findByRole("button", { name: /publish startup/i }));
    await waitFor(() => expect(body).toEqual({ reviewed_flagged: false }));
  });
});

describe("published banner", () => {
  it("shares the investor pitch page, not the founder-only view", async () => {
    mockApi({ ...signedIn(), "GET /startups/s1": { body: startup({ status: "published", progress_pct: 100 }) } });
    renderApp("/startups/s1/details");
    expect(await screen.findByText(/shareable link/i)).toHaveTextContent(`${window.location.origin}/pitch/s1`);
  });
});

describe("details", () => {
  it("sends the version with a basics update and surfaces version conflicts", async () => {
    const user = userEvent.setup();
    let body: Record<string, unknown> = {};
    mockApi({ ...signedIn(), "GET /startups/s1": { body: startup() }, "PATCH /startups/s1": (r) => ((body = r.body), err(409, "version_conflict", "x")) });
    renderApp("/startups/s1/details");
    const name = await screen.findByLabelText(/startup name/i);
    await user.clear(name);
    await user.type(name, "LedgerMesh 2");
    await user.click(screen.getByRole("button", { name: /save basics/i }));
    expect(await screen.findByText(/changed somewhere else/i)).toBeInTheDocument();
    expect(body).toMatchObject({ version: 3, name: "LedgerMesh 2" });
  });

  it("saves optional issuer details at the end of the flow and never prefills the EIN", async () => {
    const user = userEvent.setup();
    let body: Record<string, unknown> = {};
    mockApi({
      ...signedIn(),
      "GET /startups/s1": { body: startup() },
      "GET /startups/s1/public": { body: { startup: { id: "s1", name: "LedgerMesh AI", slug: "l", tagline: "T", industry: "fintech", stage: "mvp", status: "ready", funding_ask_minor: null, currency: "USD", equity_offered_pct: null, published_at: null, live_demo_url: null, owner: { display_name: "Elena R." } }, pitch: { steps: [] }, documents: [], ai_analysis: null, poc_url: null, preview: true, ai_generated: true } },
      "GET /startups/s1/artifacts": { body: { kinds: { feasibility: { latest: null, history: [] }, deck: { latest: null, history: [] }, proposal: { latest: null, history: [] }, summary: { latest: null, history: [] } }, context_version: 1, generating: false, all_ready: false } },
      "PATCH /startups/s1/issuer": (r) => ((body = r.body), { body: startup() }),
    });
    renderApp("/startups/s1/view");
    await user.type(await screen.findByLabelText(/legal entity name/i), "LedgerMesh AI, Inc.");
    await user.selectOptions(screen.getByLabelText(/state of incorporation/i), "DE");
    expect(screen.getByLabelText(/^ein/i)).toHaveValue("");
    await user.click(screen.getByRole("button", { name: /save issuer details/i }));
    expect(await screen.findByText(/enter your ein/i)).toBeInTheDocument();
    await user.type(screen.getByLabelText(/^ein/i), "12-3456789");
    await user.click(screen.getByRole("button", { name: /save issuer details/i }));
    await waitFor(() => expect(body).toEqual({ legal_entity_name: "LedgerMesh AI, Inc.", entity_state: "DE", ein: "12-3456789" }));
  });

  it("offers deletion for drafts only", async () => {
    mockApi({ ...signedIn(), "GET /startups/s1": { body: startup({ status: "draft" }) } });
    renderApp("/startups/s1/details");
    expect(await screen.findByRole("button", { name: /delete this draft/i })).toBeInTheDocument();
  });
});

describe("pitch page", () => {
  const pub = (over: Record<string, unknown> = {}) => ({
    startup: { id: "s1", name: "LedgerMesh AI", slug: "l", tagline: "T", industry: "fintech", stage: "mvp", status: "published", funding_ask_minor: 800000000, currency: "USD", equity_offered_pct: "10.00", published_at: "2026-12-03T10:00:00Z", live_demo_url: null, owner: { display_name: "Elena R." } },
    pitch: { steps: [{ key: "problem", title: "Problem", structured: { statement: "Hand reconciliation", evidence: ["12 of 15 interviews"], gaps: ["who_has_it"] } }, { key: "funding_ask", title: "Funding ask", structured: { amount_minor: 800000000, currency: "USD", use_of_funds: [{ item: "Engineering", pct: "100.00" }], gaps: [] } }] },
    documents: [{ id: "a1", kind: "deck", version: 2, format: "pptx", created_at: "2026-12-02T10:00:00Z" }],
    ai_analysis: { score: 72, verdict: "promising", highlights: [{ type: "strength", text: "Clear niche" }], advisory_scope: "information_only" },
    poc_url: null, preview: false, ai_generated: true, ...over,
  });

  it("shows the investor view with USD terms and the not-advice note", async () => {
    const user = userEvent.setup();
    mockApi({ ...signedIn("investor"), "GET /startups/s1/public": { body: pub() } });
    renderApp("/pitch/s1");
    expect(await screen.findByRole("heading", { name: "LedgerMesh AI" })).toBeInTheDocument();
    expect(screen.getByText(/AI feasibility: 72\/100/)).toBeInTheDocument();
    expect(screen.getAllByText(/not investment advice/i).length).toBeGreaterThan(0);
    await user.click(screen.getByRole("tab", { name: /round terms/i }));
    expect(screen.getByText("$8,000,000.00")).toBeInTheDocument();
    expect(screen.getByText("10.00%")).toBeInTheDocument();
    expect(screen.getByText(/held payment/i)).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: /pitch deck/i }));
    expect(screen.getByText(/not covered: who has it/i)).toBeInTheDocument();
  });

  it("shows a preview banner to the owner", async () => {
    mockApi({ ...signedIn(), "GET /startups/s1": { body: startup() }, "GET /startups/s1/public": { body: pub({ preview: true }) } });
    renderApp("/startups/s1/view");
    expect(await screen.findByText(/only you can see this/i)).toBeInTheDocument();
  });

  it("shows not found for a pitch you cannot see", async () => {
    mockApi({ ...signedIn("investor"), "GET /startups/s1/public": err(404, "not_found", "Not found.") });
    renderApp("/pitch/s1");
    expect(await screen.findByText(/does not exist or you do not have access/i)).toBeInTheDocument();
  });
});
