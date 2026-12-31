import { act, screen, waitFor } from "@testing-library/react";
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

const signedIn = (role: Role) => ({ "POST /auth/token/refresh": { body: tokens(me({ role })) } });

const summary = (over: Record<string, unknown> = {}) => ({
  id: "c1aaaaaa-0000-4000-8000-000000000001", deal_id: "d1", title: "LedgerMesh AI: SAFE agreement", status: "ACTIVE", status_version: 5, on_hold: false, hold_source: null,
  funding_mode: "phased", currency: "USD", amount_minor: 50000000, startup: { id: "s1", name: "LedgerMesh AI" },
  counterpart: { id: "u2", full_name: "Marcus Vance", role: "investor" }, countdowns: { cooling_off_ends_at: null },
  created_at: "2026-12-07T10:00:00Z", updated_at: "2026-12-07T10:00:00Z", ...over,
});
const detail = (over: Record<string, unknown> = {}) => ({
  ...summary({ id: "c1" }), founder: { id: "u1", full_name: "Elena Rostova" }, investor: { id: "u2", full_name: "Marcus Vance" }, summary_version: 2, version: 1,
  terms_snapshot: {
    instrument: "safe", investment_amount: 50000000, currency: "USD", valuation_cap: 1800000000, funding_mode: "phased", governing_law: "DE",
    funding_phases: [{ seq: 1, amount: 25000000, due_date: "2026-12-20" }, { seq: 2, amount: 25000000, due_date: "2027-03-20" }],
    milestones: [{ seq: 1, title: "SOC 2 audit", description: "", release_amount: 50000000, due_date: "2027-06-01" }],
    fees: { investor_pct: "1.00", founder_pct: "2.00" },
  },
  template_key: "", template_version: null, term_end_date: null, cooling_off_days: 14, cooling_off_started_at: null, esign_envelope_id: "",
  countdowns: { cooling_off_ends_at: null, cooling_off_started_at: null, cooling_off_days: 14 }, pending_termination: null, open_dispute: null, ...over,
});

const transition = { id: "t1", from_status: null, to_status: "DRAFT", event: "created", label: "Created", actor_kind: "system", actor_id: null, reason: "", status_version: 1, created_at: "2026-12-07T10:00:00Z" };

const workspace = (role: Role, over: Record<string, unknown> = {}, extra: Record<string, Handler> = {}) =>
  mockApi({
    ...signedIn(role),
    "GET /contracts/c1": { body: detail(over) },
    "GET /contracts/c1/history": { body: { results: [transition], next_cursor: null } },
    "GET /contracts/c1/disputes": { body: { results: [], next_cursor: null } },
    "GET /contracts/c1/record": err(404, "not_found", "Not found."),
    "GET /contracts/c1/milestones": { body: { results: [], next_cursor: null } },
    "GET /contracts/c1/statement": { body: { generated_at: "2027-01-01T00:00:00Z", funded_minor: 0, held_balance_minor: 0, released_gross_minor: 0, fees: { investor_minor: null, founder_minor: 0, investor_refunded_minor: null }, paid_out_minor: 0, refunded_minor: 0, distributions_minor: 0, entries: { results: [], next_cursor: null }, final: false } },
    "GET /payouts/account": err(404, "not_found", "Not found."),
    "GET /deals/d1/legal/risk": err(404, "no_risk_report", "None yet."),
    ...extra,
  });

describe("contracts hub", () => {
  it("lists contracts with status, amount and the next action, and flags holds", async () => {
    mockApi({
      ...signedIn("investor"),
      "GET /contracts": { body: { results: [summary({ status: "AWAITING_FUNDING" }), summary({ id: "c2bbbbbb-0000-4000-8000-000000000002", on_hold: true, hold_source: "admin", startup: { id: "s2", name: "Helios" } })], next_cursor: null } },
    });
    renderApp("/contracts");
    expect(await screen.findByText("CR-C1AAAAAA")).toBeInTheDocument();
    expect(screen.getAllByText("$500,000.00")).toHaveLength(2);
    expect(screen.getByRole("link", { name: /fund the contract/i })).toBeInTheDocument();
    expect(screen.getByText(/1 contract is on hold/i)).toBeInTheDocument();
  });

  it("shows an empty state", async () => {
    mockApi({ ...signedIn("founder"), "GET /contracts": { body: { results: [], next_cursor: null } } });
    renderApp("/contracts");
    expect(await screen.findByRole("heading", { name: /no contracts yet/i })).toBeInTheDocument();
  });
});

describe("contract workspace", () => {
  it("shows the stage, the agreed terms in dollars, payments and history", async () => {
    workspace("founder");
    renderApp("/contracts/c1");
    expect(await screen.findByRole("heading", { name: "LedgerMesh AI: SAFE agreement" })).toBeInTheDocument();
    expect(screen.getByRole("listitem", { current: "step" })).toHaveTextContent("5. Active");
    expect(screen.getByText("$18,000,000.00")).toBeInTheDocument();
    expect(screen.getByText(/payment 2 · due/i)).toBeInTheDocument();
    expect(await screen.findByText("Created")).toBeInTheDocument();
    expect(FakeSocket.all[0]!.url).toContain("/ws/contract:c1");
  });

  it("explains a hold and stops offering termination", async () => {
    workspace("founder", { on_hold: true, hold_source: "ai_review" });
    renderApp("/contracts/c1");
    expect(await screen.findByText(/this contract is on hold/i)).toBeInTheDocument();
    expect(screen.getByText(/an automated review/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /request termination/i })).not.toBeInTheDocument();
  });

  it("refetches when the socket announces a newer state, and ignores a stale one", async () => {
    let state = "ACTIVE";
    const api = workspace("founder", {}, { "GET /contracts/c1": () => ({ body: detail({ status: state, status_version: state === "ACTIVE" ? 5 : 6 }) }) });
    renderApp("/contracts/c1");
    await screen.findByRole("heading", { name: "LedgerMesh AI: SAFE agreement" });
    const before = api.find("GET", "/contracts/c1").length;
    act(() => FakeSocket.all[0]!.push("contract.state", { contract_id: "c1", status: "ACTIVE", status_version: 5, on_hold: false }));
    expect(api.find("GET", "/contracts/c1")).toHaveLength(before);
    state = "DISPUTED";
    act(() => FakeSocket.all[0]!.push("contract.state", { contract_id: "c1", status: "DISPUTED", status_version: 6, on_hold: false }));
    await waitFor(() => expect(screen.getAllByText("Disputed").length).toBeGreaterThan(0));
  });

  it("requests termination with an idempotency key", async () => {
    const api = workspace("founder", {}, { "POST /contracts/c1/terminate": { status: 201, body: { id: "r1", requested_by: "u1", requested_by_role: "founder", reason: "x", created_at: "x", expires_at: "2026-12-30T00:00:00Z", contract_id: "c1" } } });
    renderApp("/contracts/c1");
    await userEvent.click(await screen.findByRole("button", { name: /request termination/i }));
    await userEvent.type(screen.getByLabelText(/why do you want to end it/i), "We are pivoting away from this market.");
    await userEvent.click(screen.getByRole("button", { name: /send termination request/i }));
    await waitFor(() => expect(api.find("POST", "/contracts/c1/terminate")).toHaveLength(1));
    const call = api.find("POST", "/contracts/c1/terminate")[0]!;
    expect(call.body).toEqual({ reason: "We are pivoting away from this market." });
    expect(call.headers.get("Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("lets the other party agree to a pending termination, but not the requester", async () => {
    const pending = { id: "r1", requested_by: "u2", requested_by_role: "investor", reason: "Plans changed.", created_at: "x", expires_at: "2026-12-30T00:00:00Z" };
    const api = workspace("founder", { pending_termination: pending }, { "POST /contracts/c1/terminate/r1/agree": { body: detail({ status: "TERMINATED", status_version: 6 }) } });
    renderApp("/contracts/c1");
    expect(await screen.findByText(/the investor asked to end this contract/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /agree to end the contract/i }));
    await waitFor(() => expect(api.find("POST", "/contracts/c1/terminate/r1/agree")).toHaveLength(1));
  });

  it("hides the agree button from the person who asked", async () => {
    const pending = { id: "r1", requested_by: "u1", requested_by_role: "founder", reason: "Plans changed.", created_at: "x", expires_at: "2026-12-30T00:00:00Z" };
    workspace("founder", { pending_termination: pending });
    renderApp("/contracts/c1");
    expect(await screen.findByText(/you asked to end this contract/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /agree to end/i })).not.toBeInTheDocument();
  });

  it("raises a dispute against the contract", async () => {
    const api = workspace("founder", {}, { "POST /disputes": { status: 201, body: {} } });
    renderApp("/contracts/c1");
    await userEvent.click(await screen.findByRole("button", { name: /raise a dispute/i }));
    await userEvent.type(screen.getByLabelText(/what is the problem/i), "The second payment is two weeks late.");
    await userEvent.selectOptions(screen.getByLabelText(/what outcome/i), "continue");
    await userEvent.click(screen.getByRole("button", { name: "Submit" }));
    await waitFor(() => expect(api.find("POST", "/disputes")).toHaveLength(1));
    const call = api.find("POST", "/disputes")[0]!;
    expect(call.body).toEqual({ subject_type: "contract", subject_id: "c1", reason: "The second payment is two weeks late.", kind: "standard", requested_outcome: "continue" });
    expect(call.headers.get("Idempotency-Key")).toBeTruthy();
  });

  it("shows a closed dispute window in plain words", async () => {
    workspace("founder", {}, { "POST /disputes": err(422, "dispute_window_closed", "closed") });
    renderApp("/contracts/c1");
    await userEvent.click(await screen.findByRole("button", { name: /raise a dispute/i }));
    await userEvent.type(screen.getByLabelText(/what is the problem/i), "The second payment is two weeks late.");
    await userEvent.click(screen.getByRole("button", { name: "Submit" }));
    expect(await screen.findByText(/window to raise this dispute has closed/i)).toBeInTheDocument();
  });

  it("offers cooling-off cancellation to the investor only", async () => {
    const cool = { status: "COOLING_OFF", countdowns: { cooling_off_ends_at: "2026-12-21T00:00:00Z", cooling_off_started_at: "x", cooling_off_days: 14 } };
    const api = workspace("investor", cool, { "POST /contracts/c1/withdraw": { status: 201, body: {} } });
    renderApp("/contracts/c1");
    await userEvent.click(await screen.findByRole("button", { name: /cancel during cooling-off/i }));
    await userEvent.type(screen.getByLabelText(/why are you cancelling/i), "I found a better opportunity to fund.");
    await userEvent.click(screen.getByRole("button", { name: "Submit" }));
    await waitFor(() => expect(api.find("POST", "/contracts/c1/withdraw")).toHaveLength(1));
  });

  it("does not offer cooling-off cancellation to the founder", async () => {
    workspace("founder", { status: "COOLING_OFF", countdowns: { cooling_off_ends_at: "2026-12-21T00:00:00Z", cooling_off_started_at: "x", cooling_off_days: 14 } });
    renderApp("/contracts/c1");
    await screen.findByText(/cooling-off period/i);
    expect(screen.queryByRole("button", { name: /cancel during cooling-off/i })).not.toBeInTheDocument();
  });

  it("shows not found for a contract that is not yours", async () => {
    mockApi({ ...signedIn("founder"), "GET /contracts/zz": err(404, "not_found", "Not found.") });
    renderApp("/contracts/zz");
    expect(await screen.findByText(/did not load|not found/i)).toBeInTheDocument();
  });

  it("distinguishes AI-generated drafts, supports editing clauses, and shows approval reset warning", async () => {
    const draftV1 = {
      status: "ready",
      version: 1,
      content: "Agreement text",
      clauses: [{ id: "parties", title: "1. Parties", category: "parties", body: "Between Founder and Investor." }],
      draft_source: "ai_generated",
      ai_generated: true,
      legal_review_status: "unreviewed_ai_draft",
      is_legally_reviewed: false,
      is_mutually_approved: false,
      change_summary: "AI-generated v1",
      created_by: { id: "u1", full_name: "Elena" },
      created_at: "2026-12-16T10:00:00Z",
      superseded_at: null,
      finalized_at: null,
      transcript_message_count: 3,
      pdf_sha256: "a".repeat(64),
      scan_status: "clean",
      approvals: ["investor"],
      approval_details: [{ party: "investor", approved_by_name: "Marcus", approved_at: "2026-12-16T10:05:00Z" }],
    };
    const api = workspace(
      "founder",
      { status: "DRAFT", founder: { id: "u1", full_name: "Elena" }, investor: { id: "u2", full_name: "Marcus" } },
      {
        "GET /contracts/c1/draft": { body: draftV1 },
        "GET /contracts/c1/versions": { body: { results: [draftV1] } },
        "GET /contracts/c1/pdf": { body: { url: "https://files.test/v1.pdf" } },
        "GET /deals/d1/messages": { body: { results: [], latest_seq: 0, has_more_before: false } },
        "PUT /contracts/c1/draft/clauses": { body: { ...draftV1, version: 2, approvals: [], approval_details: [], ai_generated: false } },
      },
    );
    renderApp("/contracts/c1");
    expect(await screen.findByText(/AI-Generated Informational Draft \(v1\)/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /edit clauses/i }));
    expect(screen.getByText(/approvals will be reset/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /add clause/i }));
    const bodies = screen.getAllByPlaceholderText(/enter contractual clause wording/i);
    await userEvent.type(bodies[bodies.length - 1]!, "Quarterly financial statements shall be provided.");
    await userEvent.click(screen.getByRole("button", { name: /save draft v2/i }));
    await waitFor(() => expect(api.find("PUT", "/contracts/c1/draft/clauses")).toHaveLength(1));
  });

  it("waits for the AI review before sending, lets a party restart it, and never shows issue text", async () => {
    const draft = {
      status: "ready", version: 1, content: "Agreement text", clauses: [], draft_source: "structured_draft", ai_generated: true,
      legal_review_status: "mutually_approved", is_legally_reviewed: false, is_mutually_approved: true, change_summary: "", created_by: null,
      created_at: "2026-12-16T10:00:00Z", superseded_at: null, finalized_at: null, transcript_message_count: 0, pdf_sha256: "a".repeat(64),
      scan_status: "clean", approvals: ["founder", "investor"], approval_details: [], checks_complete: false, review_report: null,
    };
    const show = (body: object) =>
      workspace("founder", { status: "DRAFT" }, {
        "GET /contracts/c1/draft": { body },
        "GET /contracts/c1/versions": { body: { results: [] } },
        "GET /contracts/c1/pdf": { body: { url: "https://files.test/v1.pdf" } },
        "POST /contracts/c1/draft/review": { status: 202, body: { job_id: "j1", status: "queued" } },
      });
    const api = show(draft);
    const page = renderApp("/contracts/c1");
    expect(await screen.findByRole("button", { name: /send for e-signature/i })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: /start the review again/i }));
    await waitFor(() => expect(api.find("POST", "/contracts/c1/draft/review")).toHaveLength(1));
    page.unmount();

    show({ ...draft, checks_complete: true, review_report: { passed: false, rounds: [{ round: 1, issue_count: 2, high_count: 1 }] } });
    renderApp("/contracts/c1");
    expect(await screen.findByText(/2 issue\(s\) found, 1 high-risk/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /send for e-signature/i })).toBeEnabled();
  });
});
