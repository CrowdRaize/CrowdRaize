import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { err, me, mockApi, renderApp, resetApp, tokens } from "@/test/utils";
import type { Handler } from "@/test/utils";
import type { Role } from "@/stores/auth";

class FakeSocket {
  static all: FakeSocket[] = [];
  static OPEN = 1;
  readyState = 1;
  onopen: (() => void) | null = null;
  onmessage: ((m: { data: string }) => void) | null = null;
  onclose: ((e: { code: number }) => void) | null = null;
  constructor(public url: string) {
    FakeSocket.all.push(this);
    queueMicrotask(() => this.onopen?.());
  }
  send() {}
  close() {}
}

beforeEach(() => {
  vi.unstubAllGlobals();
  FakeSocket.all = [];
  vi.stubGlobal("WebSocket", FakeSocket);
  resetApp();
});

const DISCLAIMER = "This is an AI-generated informational draft, not legal advice. Consult a qualified lawyer before signing.";
const labels = { ai_generated: true, advisory_scope: "information_only", legal_disclaimer: true, disclaimer: DISCLAIMER };
const qa = (n: number) => ({ id: `q${n}`, question: `Question ${n}?`, answer: `Answer ${n}.`, created_at: "2026-12-07T10:00:00Z" });
const report = (over: Record<string, unknown> = {}) => ({
  id: "r1", deal_id: "d1", party: "founder", source: "current_terms", jurisdiction: "US-DE", jurisdiction_label: "US federal + Delaware",
  summary: "One term needs attention.",
  risks: [
    { id: "k1", term_key: "board_seat", clause_ref: null, severity: "low", explanation: "Low explanation.", guidance: "Low guidance." },
    { id: "k2", term_key: "liquidation_preference", clause_ref: null, severity: "high", explanation: "High explanation.", guidance: "High guidance." },
  ],
  created_at: "2026-12-07T10:00:00Z", ai_model: "m", ai_prompt_version: "legal_risk@v1", ...labels, qa: [qa(1)], ...over,
});
const NO_REPORT = err(404, "no_risk_report", "None yet.");
const signedIn = (role: Role, id = role === "investor" ? "u2" : "u1") => ({ "POST /auth/token/refresh": { body: tokens(me({ role, id })) } });

const room = (extra: Record<string, Handler>, over: Record<string, unknown> = {}) =>
  mockApi({
    ...signedIn("founder"),
    "GET /deals/d1": {
      body: {
        id: "d1", status: "open", my_party: "founder", startup: { id: "s1", name: "LedgerMesh AI", industry: "fintech", stage: "mvp" },
        counterpart: { id: "u2", full_name: "Marcus Vance", party: "investor" }, last_message: null, unread_count: 0, contract_id: null, has_summary: false,
        created_at: "2026-12-07T10:00:00Z", updated_at: "2026-12-07T10:00:00Z", founder: { id: "u1", full_name: "Elena Rostova" }, investor: { id: "u2", full_name: "Marcus Vance" },
        abandoned_by: null, abandoned_reason: null, abandoned_at: null, last_message_seq: 0, my_last_read_seq: 0, ...over,
      },
    },
    "GET /deals/d1/messages": { body: { results: [], latest_seq: 0, has_more_before: false } },
    "POST /deals/d1/read": { status: 204 },
    "GET /deals/d1/terms": { body: { terms: [], deal_status: "open", locked: false } },
    "GET /deals/d1/terms/allowed": { body: { mode: "template_only", instrument: null, allowed_term_keys: [], source: "default" } },
    "GET /deals/d1/offers": { body: { offers: [], results: [], next_cursor: null } },
    "GET /deals/d1/positions": { body: { positions: [], numeric_term_keys: [] } },
    "GET /deals/d1/agent/outputs": { body: { results: [], next_cursor: null } },
    "GET /deals/d1/termsheet": { body: { deal_id: "d1", generated_at: "x", currency: "USD", sections: [], completeness_pct: 0, open_required_keys: [] } },
    "GET /deals/d1/summary": err(404, "not_found", "Not found."),
    ...extra,
  });
const panel = async () => within(await screen.findByRole("region", { name: "Legal guidance" }));

const contract = (over: Record<string, unknown> = {}) => ({
  id: "c1", deal_id: "d1", title: "LedgerMesh AI: SAFE agreement", status: "DRAFT", status_version: 5, on_hold: false, hold_source: null, funding_mode: "lump_sum",
  currency: "USD", amount_minor: 50000000, startup: { id: "s1", name: "LedgerMesh AI" }, counterpart: { id: "u2", full_name: "Marcus Vance", role: "investor" },
  created_at: "2026-12-07T10:00:00Z", updated_at: "2026-12-07T10:00:00Z", founder: { id: "u1", full_name: "Elena Rostova" }, investor: { id: "u2", full_name: "Marcus Vance" },
  summary_version: 2, version: 1, terms_snapshot: { instrument: "safe", investment_amount: 50000000, currency: "USD", fees: {} }, template_key: "", template_version: null,
  term_end_date: null, cooling_off_days: 14, cooling_off_started_at: null, esign_envelope_id: "",
  countdowns: { cooling_off_ends_at: null, cooling_off_started_at: null, cooling_off_days: 14 }, pending_termination: null, open_dispute: null, ...over,
});
const draft = (over: Record<string, unknown> = {}) => ({
  status: "ready", version: 1, content: "Agreement text",
  clauses: [
    { id: "parties", title: "1. Parties", category: "parties", body: "Between the two of you." },
    { id: "price", title: "2. Price", category: "investment", body: "The price is agreed." },
  ],
  draft_source: "structured_draft", ai_generated: true, legal_review_status: "unreviewed_ai_draft", is_legally_reviewed: false, is_mutually_approved: false,
  change_summary: "", created_by: null, created_at: "2026-12-16T10:00:00Z", superseded_at: null, finalized_at: null, transcript_message_count: 0,
  pdf_sha256: "a".repeat(64), scan_status: "clean", approvals: [], approval_details: [], checks_complete: true, review_report: null,
  numeric_check: { passed: true, checked_count: 4, mismatches: [], unmatched: [] }, disclaimer: DISCLAIMER, ...over,
});
const workspace = (extra: Record<string, Handler> = {}, over: Record<string, unknown> = {}, role: Role = "founder", id?: string) =>
  mockApi({
    ...signedIn(role, id),
    "GET /contracts/c1": { body: contract(over) },
    "GET /contracts/c1/history": { body: { results: [], next_cursor: null } },
    "GET /contracts/c1/disputes": { body: { results: [], next_cursor: null } },
    "GET /contracts/c1/draft": { body: draft() },
    "GET /contracts/c1/versions": { body: { results: [] } },
    "GET /contracts/c1/pdf": { body: { url: "https://files.test/v1.pdf" } },
    "GET /contracts/c1/signatures": { body: { results: [] } },
    "GET /contracts/c1/record": err(404, "not_found", "Not found."),
    "GET /contracts/c1/milestones": { body: { results: [], next_cursor: null } },
    "GET /contracts/c1/statement": { body: { generated_at: "2027-01-01T00:00:00Z", funded_minor: 0, held_balance_minor: 0, released_gross_minor: 0, fees: { investor_minor: null, founder_minor: 0, investor_refunded_minor: null }, paid_out_minor: 0, refunded_minor: 0, distributions_minor: 0, entries: { results: [], next_cursor: null }, final: false } },
    "GET /payouts/account": err(404, "not_found", "Not found."),
    "GET /deals/d1/messages": { body: { results: [], latest_seq: 0, has_more_before: false } },
    "GET /deals/d1/legal/risk": NO_REPORT,
    ...extra,
  });

describe("private legal guidance", () => {
  it("starts an analysis and shows the report when the job finishes, most serious risk first", async () => {
    let done = false;
    const api = room({
      "GET /deals/d1/legal/risk": () => (done ? { body: report() } : NO_REPORT),
      "POST /deals/d1/legal/risk": { status: 202, body: { job_id: "j1", status: "queued" } },
      "GET /jobs/j1": () => {
        done = true;
        return { body: { id: "j1", status: "succeeded", error: null } };
      },
    });
    renderApp("/deals/d1");
    const p = await panel();
    await userEvent.click(await p.findByRole("button", { name: "Check my legal risks" }));
    expect(await p.findByText("One term needs attention.")).toBeInTheDocument();
    expect(api.find("POST", "/deals/d1/legal/risk")).toHaveLength(1);
    const risks = within(p.getByRole("list", { name: "Risks" })).getAllByRole("listitem");
    expect(risks[0]).toHaveTextContent("High explanation.");
    expect(risks[1]).toHaveTextContent("Low explanation.");
    expect(p.getByText(DISCLAIMER)).toBeInTheDocument();
  });

  it("says so when the analysis fails, and allows another try", async () => {
    room({
      "GET /deals/d1/legal/risk": NO_REPORT,
      "POST /deals/d1/legal/risk": { status: 202, body: { job_id: "j1", status: "queued" } },
      "GET /jobs/j1": { body: { id: "j1", status: "failed", error: { code: "ai_unavailable" } } },
    });
    renderApp("/deals/d1");
    const p = await panel();
    await userEvent.click(await p.findByRole("button", { name: "Check my legal risks" }));
    expect(await p.findByText(/the AI is unavailable right now/i)).toBeInTheDocument();
    expect(p.getByRole("button", { name: "Check my legal risks" })).toBeEnabled();
  });

  it("answers a question without a report, above the older ones", async () => {
    const api = room({ "GET /deals/d1/legal/risk": { body: report() }, "POST /deals/d1/legal/risk/questions": { body: { ...qa(2), ...labels } } });
    renderApp("/deals/d1");
    const p = await panel();
    await userEvent.type(await p.findByLabelText("Ask a legal question"), "  Question 2?  ");
    await userEvent.click(p.getByRole("button", { name: "Ask" }));
    expect(await p.findByText("Answer 2.")).toBeInTheDocument();
    expect(api.find("POST", "/deals/d1/legal/risk/questions")[0]!.body).toEqual({ question: "Question 2?" });
    expect(within(p.getByRole("list", { name: "Your questions" })).getAllByRole("listitem")[0]).toHaveTextContent("Answer 2.");
    expect(p.getByLabelText("Ask a legal question")).toHaveValue("");
  });

  it("shows an answer even before any report exists", async () => {
    room({ "GET /deals/d1/legal/risk": NO_REPORT, "POST /deals/d1/legal/risk/questions": { body: { ...qa(2), ...labels } } });
    renderApp("/deals/d1");
    const p = await panel();
    await userEvent.type(await p.findByLabelText("Ask a legal question"), "Question 2?");
    await userEvent.click(p.getByRole("button", { name: "Ask" }));
    expect(await p.findByText("Answer 2.")).toBeInTheDocument();
  });

  it("keeps earlier answers on screen while there is no report", async () => {
    let n = 1;
    room({ "GET /deals/d1/legal/risk": NO_REPORT, "POST /deals/d1/legal/risk/questions": () => ({ body: { ...qa(++n), ...labels } }) });
    renderApp("/deals/d1");
    const p = await panel();
    for (const answer of ["Answer 2.", "Answer 3."]) {
      await userEvent.type(await p.findByLabelText("Ask a legal question"), "Why?");
      await userEvent.click(p.getByRole("button", { name: "Ask" }));
      expect(await p.findByText(answer)).toBeInTheDocument();
    }
    expect(p.getByText("Answer 2.")).toBeInTheDocument();
  });

  it("keeps the question when the daily limit is reached", async () => {
    room({ "GET /deals/d1/legal/risk": NO_REPORT, "POST /deals/d1/legal/risk/questions": err(429, "rate_limited", "x", { limit: 20, reset_at: "2026-12-08T00:00:00Z", retry_after: 50400 }) });
    renderApp("/deals/d1");
    const p = await panel();
    await userEvent.type(await p.findByLabelText("Ask a legal question"), "One more?");
    await userEvent.click(p.getByRole("button", { name: "Ask" }));
    expect(await p.findByText(/today's 20 legal questions/i)).toBeInTheDocument();
    expect(p.getByLabelText("Ask a legal question")).toHaveValue("One more?");
  });

  it("is read-only on an abandoned deal", async () => {
    room({ "GET /deals/d1/legal/risk": { body: report() } }, { status: "abandoned" });
    renderApp("/deals/d1");
    const p = await panel();
    expect(await p.findByText("One term needs attention.")).toBeInTheDocument();
    expect(p.queryByRole("button")).not.toBeInTheDocument();
  });

  it("is on the contract page for a party, and never asked for by an admin", async () => {
    workspace();
    const page = renderApp("/contracts/c1");
    await panel();
    page.unmount();
    resetApp();
    const api = workspace({}, {}, "admin", "a1");
    renderApp("/contracts/c1");
    await screen.findByRole("heading", { name: "LedgerMesh AI: SAFE agreement" });
    expect(screen.queryByRole("region", { name: "Legal guidance" })).not.toBeInTheDocument();
    expect(api.find("GET", "/deals/d1/legal/risk")).toHaveLength(0);
  });
});

describe("contract draft page", () => {
  it("lists the clauses to jump to, with the disclaimer and the number check", async () => {
    workspace();
    renderApp("/contracts/c1/draft");
    const nav = within(await screen.findByRole("navigation", { name: "Clauses" }));
    expect(nav.getByRole("link", { name: "2. Price" })).toHaveAttribute("href", "#clause-price");
    expect(document.getElementById("clause-price")).toHaveTextContent("The price is agreed.");
    expect(screen.getByText(DISCLAIMER)).toBeInTheDocument();
    expect(screen.getByText(/numbers match the agreed terms/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve Draft v1" })).toBeInTheDocument();
  });

  it("warns when agreed numbers are missing, and blocks approval", async () => {
    workspace({ "GET /contracts/c1/draft": { body: draft({ numeric_check: { passed: false, checked_count: 4, mismatches: [{ term_key: "investment_amount", expected: "x", found: null, reason: "not_in_text" }], unmatched: [] } }) } });
    renderApp("/contracts/c1/draft");
    expect(await screen.findByText(/does not match the agreed terms: investment amount/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve Draft v1" })).toBeDisabled();
  });
});

describe("private briefing page", () => {
  const briefing = {
    contract_id: "c1", contract_version: 1, party: "founder", protections: ["You keep control."], obligations: ["Send updates."], risks: ["Money may be late."],
    deadlines: [{ label: "First payment", date: "2027-01-20" }], scenarios: [{ if: "Money is late", then: "The contract can end." }],
    plain_text: `${DISCLAIMER}\n\nThis is what you agreed.`, reading_ease: 72.5, readability_ok: true, created_at: "2026-12-07T10:00:00Z", ...labels,
  };
  it("shows each section and prints the disclaimer once", async () => {
    workspace({ "GET /contracts/c1/briefing": { body: briefing } });
    renderApp("/contracts/c1/briefing");
    expect(await screen.findByText("You keep control.")).toBeInTheDocument();
    expect(screen.getByText("Send updates.")).toBeInTheDocument();
    expect(screen.getByText("Money may be late.")).toBeInTheDocument();
    expect(screen.getByText("January 20, 2027")).toBeInTheDocument();
    expect(screen.getByText("The contract can end.")).toBeInTheDocument();
    expect(screen.getByText("This is what you agreed.")).toBeInTheDocument();
    expect(screen.getAllByText(DISCLAIMER)).toHaveLength(1);
  });

  it("warns when the briefing is for an older version", async () => {
    workspace({ "GET /contracts/c1/briefing": { body: briefing } }, { version: 2 });
    renderApp("/contracts/c1/briefing");
    expect(await screen.findByText(/describes version 1.*version 2/i)).toBeInTheDocument();
  });

  it("explains that a briefing is still being prepared", async () => {
    workspace({ "GET /contracts/c1/briefing": err(404, "not_found", "Not found.") });
    renderApp("/contracts/c1/briefing");
    expect(await screen.findByText(/being prepared/i)).toBeInTheDocument();
  });

  it("is not offered to an admin", async () => {
    const api = workspace({}, {}, "admin", "a1");
    renderApp("/contracts/c1");
    await screen.findByRole("heading", { name: "LedgerMesh AI: SAFE agreement" });
    expect(screen.queryByRole("link", { name: /private briefing/i })).not.toBeInTheDocument();
    expect(api.find("GET", "/contracts/c1/record")).toHaveLength(0);
  });
});

describe("signing", () => {
  it("asks the signing service to come back to the return page", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, origin: "http://localhost:3000", pathname: "/contracts/c1", assign });
    const api = workspace(
      {
        "GET /contracts/c1/signatures": { body: { results: [{ party: "founder", status: "sent", signed_at: null }, { party: "investor", status: "sent", signed_at: null }] } },
        "POST /contracts/c1/signing-url": { body: { url: "https://sign.test/x" } },
      },
      { status: "PENDING_SIGNATURES" },
    );
    renderApp("/contracts/c1");
    await userEvent.click(await screen.findByRole("button", { name: "Open signing page" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://sign.test/x"));
    expect(api.find("POST", "/contracts/c1/signing-url")[0]!.body).toEqual({ return_url: "http://localhost:3000/contracts/c1/signing-complete" });
  });

  it("waits for the server to confirm a signature and never sends one itself", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let status = "sent";
      const api = workspace(
        { "GET /contracts/c1/signatures": () => ({ body: { results: [{ party: "founder", status, signed_at: null }, { party: "investor", status: "sent", signed_at: null }] } }) },
        { status: "PENDING_SIGNATURES" },
      );
      renderApp("/contracts/c1/signing-complete");
      expect(await screen.findByText(/waiting for the signing service to confirm/i)).toBeInTheDocument();
      status = "signed";
      await act(() => vi.advanceTimersByTimeAsync(3500));
      expect(await screen.findByText(/your signature is recorded/i)).toBeInTheDocument();
      expect(api.calls.filter((c) => c.method !== "GET" && c.path.startsWith("/contracts"))).toHaveLength(0);
    } finally {
      vi.useRealTimers();
    }
  });

  it("says when both have signed", async () => {
    workspace({}, { status: "AWAITING_FUNDING" });
    renderApp("/contracts/c1/signing-complete");
    expect(await screen.findByText(/both of you have signed/i)).toBeInTheDocument();
  });

  it("shows the permanent record of a signed contract", async () => {
    workspace(
      {
        "GET /contracts/c1/record": {
          body: {
            id: "rec1", contract_id: "c1", contract_version: 1, signed_pdf_sha256: "f".repeat(64), created_at: "2026-12-20T10:00:00Z", immutable: true, legal_disclaimer: true, disclaimer: DISCLAIMER,
            signatures: [{ party: "founder", signed_at: "2026-12-19T10:00:00Z" }, { party: "investor", signed_at: "2026-12-20T10:00:00Z" }],
          },
        },
      },
      { status: "AWAITING_FUNDING" },
    );
    renderApp("/contracts/c1");
    const record = within(await screen.findByRole("region", { name: "Deal record" }));
    expect(record.getByText("f".repeat(64))).toBeInTheDocument();
    expect(record.getByText(/december 19, 2026/i)).toBeInTheDocument();
  });
});
