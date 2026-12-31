import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CONFIG, err, me, mockApi, renderApp, resetApp, tokens, type Handler, type Reply } from "@/test/utils";

beforeEach(() => {
  vi.unstubAllGlobals();
  resetApp();
});

const signedIn = { "POST /auth/token/refresh": { body: tokens(me()) } };
const startup = (id: string, name: string) => ({ id, name, industry: "fintech", stage: "mvp", status: "draft", progress_pct: 40, next_action: "continue_pitch", version: 1 });
const step = (id: string, text: string, linked = false) => ({ text, measurable_outcome: `${text} by Friday`, item_id: id, linked_existing: linked });
const item = (id: string, text: string, over: Record<string, unknown> = {}) => ({ id, text, measurable_outcome: `${text} by Friday`, status: "open", source_message: "a1", completed_at: null, created_at: "2026-12-01T10:00:00Z", status_changed_at: null, age_days: 2, ...over });
const question = (id: string, content: string) => ({ id, role: "user", content, steps: [], route: null, confidence: null, citations: [], ai_generated: false, ai_model: "", ai_prompt_version: "", advisory_scope: null, created_at: "2026-12-01T10:00:00Z" });
const answer = (id: string, content: string, over: Record<string, unknown> = {}) => ({ ...question(id, content), role: "assistant", steps: [step("i1", "Call 10 customers")], route: "kb", confidence: 0.8, ai_generated: true, advisory_scope: "information_only", ...over });

const HISTORY = [answer("a1", "Talk to people first."), question("u1", "Where do I start?")];
const base = (over: Record<string, Handler> = {}) => ({
  ...signedIn,
  "GET /startups/s1": { body: startup("s1", "PayGrid") },
  "GET /mentor/s1/history": { body: { results: HISTORY, next_cursor: null } },
  "GET /mentor/s1/action-items": { body: { results: [item("i1", "Call 10 customers")], next_cursor: null } },
  ...over,
});

const frame = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
/** Sent in 7-byte pieces, so frames and multi-byte characters are cut in the middle. */
const sse = (text: string): Reply => {
  const bytes = new TextEncoder().encode(text);
  const body = new ReadableStream({
    start(c) {
      for (let i = 0; i < bytes.length; i += 7) c.enqueue(bytes.slice(i, i + 7));
      c.close();
    },
  });
  return { raw: body, headers: { "Content-Type": "text/event-stream; charset=utf-8" } };
};

async function askQuestion(text: string) {
  const u = userEvent.setup();
  await u.type(await screen.findByLabelText("Your question"), text);
  await u.click(screen.getByRole("button", { name: "Ask" }));
}

describe("choosing a startup", () => {
  it("opens the only startup directly", async () => {
    mockApi(base({ "GET /startups": { body: { results: [startup("s1", "PayGrid")], next_cursor: null } } }));
    const { router } = renderApp("/mentor");
    expect(await screen.findByRole("heading", { name: "Mentor for PayGrid" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/mentor/s1");
  });

  it("lists several startups, and offers to create one when there are none", async () => {
    mockApi({ ...signedIn, "GET /startups": { body: { results: [startup("s1", "PayGrid"), startup("s2", "Helios")], next_cursor: null } } });
    const view = renderApp("/mentor");
    expect(await screen.findByRole("link", { name: /helios/i })).toHaveAttribute("href", "/mentor/s2");
    view.unmount();
    resetApp();
    mockApi({ ...signedIn, "GET /startups": { body: { results: [], next_cursor: null } } });
    renderApp("/mentor");
    expect(await screen.findByRole("link", { name: /create your first startup/i })).toHaveAttribute("href", "/startups/new");
  });

  it("is for founders only", async () => {
    const api = mockApi({ "POST /auth/token/refresh": { body: tokens(me({ role: "investor" })) } });
    renderApp("/mentor/s1");
    expect(await screen.findByText(/403/)).toBeInTheDocument();
    expect(api.calls.some((c) => c.path.startsWith("/mentor"))).toBe(false);
  });

  it("says not found for someone else's startup", async () => {
    mockApi({ ...signedIn, "GET /startups/s9": err(404, "not_found", "Not found."), "GET /mentor/s9/history": err(404, "not_found", "Not found.") });
    renderApp("/mentor/s9");
    expect(await screen.findByText(/does not exist or you do not have access/i)).toBeInTheDocument();
  });
});

describe("conversation", () => {
  it("shows the stored conversation oldest first, labels answers as AI and shows the disclaimer", async () => {
    mockApi(base());
    renderApp("/mentor/s1");
    const log = await screen.findByRole("log", { name: "Conversation" });
    expect(log.textContent!.indexOf("Where do I start?")).toBeLessThan(log.textContent!.indexOf("Talk to people first."));
    expect(within(screen.getByRole("article", { name: "Mentor answer" })).getByText(CONFIG.texts.ai_generated_label)).toBeInTheDocument();
    expect(screen.getAllByText(new RegExp(CONFIG.texts.ai_info_disclaimer))).toHaveLength(2); // page intro and footer
  });

  it("streams an answer, then shows the stored message with its steps and refreshes the items", async () => {
    const done = { user_message: question("u2", "How do I price?"), message: answer("a2", "Start at €49.\n\nRaise it later.", { steps: [step("i2", "Test 3 prices")] }) };
    const api = mockApi(
      base({
        "POST /mentor/s1/messages": sse(frame("token", { text: "Start at €49.\n\n" }) + frame("token", { text: "Raise it later." }) + frame("meta", { route: "kb" }) + frame("done", done)),
      }),
    );
    renderApp("/mentor/s1");
    await askQuestion("How do I price?");
    expect(await screen.findByText(/Start at €49\.\s+Raise it later\./)).toBeInTheDocument();
    expect(await screen.findByRole("checkbox", { name: /test 3 prices/i })).toBeInTheDocument();
    const [post] = api.find("POST", "/mentor/s1/messages");
    expect(post!.headers.get("Accept")).toBe("text/event-stream");
    expect(post!.body).toEqual({ content: "How do I price?" });
    expect(screen.getByLabelText("Your question")).toHaveValue("");
    expect(screen.getAllByText("How do I price?")).toHaveLength(1);
    await waitFor(() => expect(api.find("GET", "/mentor/s1/action-items")).toHaveLength(2));
  });

  it("shows the text while it is still arriving", async () => {
    let finish = () => {};
    const raw = new ReadableStream({
      start(c) {
        const e = new TextEncoder();
        c.enqueue(e.encode(frame("token", { text: "First part" })));
        finish = () => {
          c.enqueue(e.encode(frame("done", { user_message: question("u2", "Q"), message: answer("a2", "First part and the rest") })));
          c.close();
        };
      },
    });
    mockApi(base({ "POST /mentor/s1/messages": { raw, headers: { "Content-Type": "text/event-stream" } } }));
    renderApp("/mentor/s1");
    await askQuestion("Q");
    expect(await screen.findByText("First part")).toBeInTheDocument();
    finish();
    expect(await screen.findByText("First part and the rest")).toBeInTheDocument();
    expect(screen.queryByText("First part")).not.toBeInTheDocument();
  });

  it("looks again on the server when the stream breaks before the end", async () => {
    let asked = false;
    const api = mockApi(
      base({
        "POST /mentor/s1/messages": () => {
          asked = true;
          return sse(frame("token", { text: "Half an ans" }));
        },
        "GET /mentor/s1/history": () => ({ body: { results: asked ? [answer("a2", "The full answer"), question("u2", "Q?"), ...HISTORY] : HISTORY, next_cursor: null } }),
      }),
    );
    renderApp("/mentor/s1");
    await askQuestion("Q?");
    expect(await screen.findByText(/connection was lost/i)).toBeInTheDocument();
    expect(await screen.findByText("The full answer")).toBeInTheDocument();
    expect(api.find("POST", "/mentor/s1/messages")).toHaveLength(1);
  });

  it.each([
    [429, "ai_quota_exceeded", /today's AI allowance/i],
    [409, "turn_in_progress", /still answering another question/i],
    [503, "ai_paused", /paused until January 1, 2027/i],
    [503, "ai_unavailable", /unavailable right now/i],
    [502, "ai_invalid_output", /unusable answer/i],
  ])("keeps the question when the API answers %i %s", async (status, code, text) => {
    mockApi(base({ "POST /mentor/s1/messages": err(status, code, "Server text", { until: "2027-01-01T12:00:00Z" }) }));
    renderApp("/mentor/s1");
    await askQuestion("My question");
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.getByLabelText("Your question")).toHaveValue("My question");
  });

  it("sends with Enter, not with Shift+Enter, and never sends blanks", async () => {
    const api = mockApi(base({ "POST /mentor/s1/messages": { status: 201, body: { user_message: question("u2", "a\nb"), message: answer("a2", "Fine.") } } }));
    renderApp("/mentor/s1");
    const u = userEvent.setup();
    const box = await screen.findByLabelText("Your question");
    await u.type(box, "   {Enter}");
    expect(api.find("POST", "/mentor/s1/messages")).toHaveLength(0);
    await u.clear(box);
    await u.type(box, "a{Shift>}{Enter}{/Shift}b{Enter}");
    await screen.findByText("Fine.");
    expect(api.find("POST", "/mentor/s1/messages").map((c) => c.body)).toEqual([{ content: "a\nb" }]);
  });

  it("offers starter questions in an empty conversation", async () => {
    const api = mockApi(
      base({
        "GET /mentor/s1/history": { body: { results: [], next_cursor: null } },
        "POST /mentor/s1/messages": { status: 201, body: { user_message: question("u2", "x"), message: answer("a2", "Focus.") } },
      }),
    );
    renderApp("/mentor/s1");
    await userEvent.setup().click(await screen.findByRole("button", { name: /focus on this month/i }));
    expect(await screen.findByText("Focus.")).toBeInTheDocument();
    expect(api.find("POST", "/mentor/s1/messages")[0]!.body).toEqual({ content: "What should I focus on this month?" });
  });

  it("loads earlier messages above the newer ones", async () => {
    const api = mockApi(
      base({
        "GET /mentor/s1/history": () => {
          const cursor = api.calls.at(-1)!.search.get("cursor");
          return { body: cursor ? { results: [question("u0", "Very first question")], next_cursor: null } : { results: HISTORY, next_cursor: "c2" } };
        },
      }),
    );
    renderApp("/mentor/s1");
    await userEvent.setup().click(await screen.findByRole("button", { name: /load earlier/i }));
    await screen.findByText("Very first question");
    const text = screen.getByRole("log").textContent!;
    expect(text.indexOf("Very first question")).toBeLessThan(text.indexOf("Where do I start?"));
    expect(screen.queryByRole("button", { name: /load earlier/i })).not.toBeInTheDocument();
  });

  it("links web sources only when they are http(s)", async () => {
    const citations = [
      { type: "web", ref: "1", title: "Good site", url: "https://example.com/a", snippet: "ok" },
      { type: "web", ref: "2", title: "Bad site", url: "javascript:alert(1)", snippet: "no" },
      { type: "chunk", ref: "kb_doc:1#0", title: "Our guide", snippet: "guide" },
    ];
    mockApi(base({ "GET /mentor/s1/history": { body: { results: [answer("a1", "See sources.", { route: "web", citations })], next_cursor: null } } }));
    renderApp("/mentor/s1");
    await userEvent.setup().click(await screen.findByText("Sources (3)"));
    expect(screen.getByRole("link", { name: "Good site" })).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.queryByRole("link", { name: "Bad site" })).not.toBeInTheDocument();
    expect(screen.getByText("Our guide")).toBeInTheDocument();
    expect(screen.getByText(/based on a web search/i)).toBeInTheDocument();
  });
});

describe("checklist and action items", () => {
  it("ticks and unticks a step, and the panel follows", async () => {
    let status = "open";
    const api = mockApi(
      base({
        "PATCH /mentor/s1/action-items/i1": ({ body }) => {
          status = String(body.status);
          return { body: item("i1", "Call 10 customers", { status, completed_at: status === "done" ? "2026-12-02T10:00:00Z" : null, age_days: status === "open" ? 2 : null }) };
        },
      }),
    );
    renderApp("/mentor/s1");
    const u = userEvent.setup();
    const box = await screen.findByRole("checkbox", { name: /call 10 customers/i });
    await waitFor(() => expect(box).toBeEnabled());
    await u.click(box);
    await waitFor(() => expect(box).toBeChecked());
    expect(screen.getByRole("button", { name: "Done (1)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open (0)" })).toBeInTheDocument();
    await u.click(box);
    await waitFor(() => expect(box).not.toBeChecked());
    expect(api.find("PATCH", "/mentor/s1/action-items/i1").map((c) => c.body)).toEqual([{ status: "done" }, { status: "open" }]);
  });

  it("filters, dismisses and reopens, and reads every page of items", async () => {
    const api = mockApi(
      base({
        "GET /mentor/s1/action-items": () => {
          const cursor = api.calls.at(-1)!.search.get("cursor");
          return { body: cursor ? { results: [item("i3", "Old and finished", { status: "done", completed_at: "2026-11-02T10:00:00Z", age_days: null })], next_cursor: null } : { results: [item("i1", "Call 10 customers", { age_days: 9 })], next_cursor: "p2" } };
        },
        "PATCH /mentor/s1/action-items/i1": ({ body }) => ({ body: item("i1", "Call 10 customers", { status: body.status, status_changed_at: "2026-12-03T10:00:00Z", age_days: body.status === "open" ? 9 : null }) }),
      }),
    );
    renderApp("/mentor/s1");
    const u = userEvent.setup();
    const panel = within(await screen.findByRole("region", { name: "Action items" }));
    expect(await panel.findByText("Open for 9 days")).toBeInTheDocument();
    await u.click(panel.getByRole("button", { name: "Done (1)" }));
    expect(panel.getByText("Old and finished")).toBeInTheDocument();
    await u.click(panel.getByRole("button", { name: "Open (1)" }));
    await u.click(panel.getByRole("button", { name: "Dismiss: Call 10 customers" }));
    await u.click(await panel.findByRole("button", { name: "Dismissed (1)" }));
    expect(screen.getByRole("checkbox", { name: /call 10 customers/i })).toBeDisabled();
    await u.click(panel.getByRole("button", { name: "Reopen: Call 10 customers" }));
    expect(await panel.findByRole("button", { name: "Open (1)" })).toBeInTheDocument();
    expect(api.find("GET", "/mentor/s1/action-items")[0]!.search.get("status")).toBe("all");
  });

  it("shows a tick at once and takes it back when saving fails", async () => {
    mockApi(base());
    renderApp("/mentor/s1");
    const box = await screen.findByRole("checkbox", { name: /call 10 customers/i });
    await waitFor(() => expect(box).toBeEnabled());
    const mocked = globalThis.fetch;
    let fail = () => {};
    vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) => (init?.method === "PATCH" ? new Promise((_, reject) => (fail = () => reject(new TypeError("offline")))) : mocked(input, init)));
    await userEvent.setup().click(box);
    await waitFor(() => expect(box).toBeChecked());
    fail();
    await waitFor(() => expect(box).not.toBeChecked());
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("reloads the items when one was changed on another device", async () => {
    const api = mockApi(base({ "PATCH /mentor/s1/action-items/i1": err(409, "illegal_transition", "Reopen it first.", { from: "dismissed", to: "done", allowed: ["open"] }) }));
    renderApp("/mentor/s1");
    await userEvent.setup().click(await screen.findByRole("button", { name: "Mark done: Call 10 customers" }));
    expect(await screen.findByText(/changed somewhere else/i)).toBeInTheDocument();
    await waitFor(() => expect(api.find("GET", "/mentor/s1/action-items")).toHaveLength(2));
  });
});
