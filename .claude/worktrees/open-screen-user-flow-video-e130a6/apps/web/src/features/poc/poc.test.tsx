import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { err, me, mockApi, renderApp, resetApp, tokens } from "@/test/utils";
import type { Handler } from "@/test/utils";

beforeEach(() => {
  vi.unstubAllGlobals();
  resetApp();
});

const ME_ID = "u1";
const founder = { "POST /auth/token/refresh": { body: tokens(me({ id: ME_ID, role: "founder" })) } };

const startup = { id: "s1", name: "LedgerMesh AI", slug: "l", tagline: "", industry: "fintech", stage: "mvp", status: "published", funding_ask_minor: null, currency: "USD", equity_offered_pct: null, live_demo_url: null, moderation_state: "ok", published_at: null, version: 1, created_at: "2026-12-01T00:00:00Z" };
const poc = (over: Record<string, unknown> = {}) => ({
  poc_id: "p1", status: "draft", template: "saas_dashboard", tier: "default", live_version: null, latest_version: 2, version_count: 2, expires_at: null, last_edited_at: "2026-12-08T10:00:00Z", published_at: null,
  generation_job_id: null, last_generation_error: null, check_summary: { status: "pass" }, usage: { ai_edits_used: 3, ai_edits_limit: 20 }, snapshot_pending: false, ai_generated: true, ...over,
});
const version = (v: number, over: Record<string, unknown> = {}) => ({ version: v, parent_version: v > 1 ? v - 1 : null, edit_source: v === 1 ? "generation" : "visual", ai_generated: v === 1, created_by_name: "Elena Rostova", created_at: "2026-12-08T10:00:00Z", check_status: "pass", is_live: false, ...over });
const detail = (v: number) => ({ ...version(v), ai_model: "m", ai_prompt_version: "1", patch: null, check_report: null, spec: { branding: { product_name: "LedgerMesh", tagline: "Close the books", colors: { primary: "#174a80", secondary: "#2878d0", background: "#ffffff", text: "#172b45" } } } });
const members = [{ user_id: ME_ID, full_name: "Elena Rostova", role: "owner", joined_at: "2026-12-01T00:00:00Z" }, { user_id: "u7", full_name: "Sam Editor", role: "editor", joined_at: "2026-12-03T00:00:00Z" }];

const studio = (pocBody: unknown, extra: Record<string, Handler> = {}, who = members) =>
  mockApi({
    ...founder,
    "GET /startups/s1": { body: startup },
    "GET /startups/s1/poc": { body: { poc: pocBody } },
    "GET /startups/s1/members": { body: { results: who } },
    "GET /pocs/p1/versions": { body: { results: [version(2), version(1)], next_cursor: null } },
    "GET /pocs/p1/versions/2": { body: detail(2) },
    ...extra,
  });

describe("PoC studio", () => {
  it("offers to build a demo when there is none and starts generation", async () => {
    const api = studio(null, { "POST /startups/s1/poc": { status: 202, body: { job_id: "j1" } } });
    const user = userEvent.setup();
    renderApp("/startups/s1/demo");
    await user.click(await screen.findByRole("button", { name: /generate my demo/i }));
    await waitFor(() => expect(api.find("POST", "/startups/s1/poc")).toHaveLength(1));
  });

  it("explains an unfinished pitch in words", async () => {
    studio(null, { "POST /startups/s1/poc": err(409, "context_missing", "Finish your pitch first.") });
    const user = userEvent.setup();
    renderApp("/startups/s1/demo");
    await user.click(await screen.findByRole("button", { name: /generate my demo/i }));
    expect(await screen.findByText(/finish your pitch first/i)).toBeInTheDocument();
  });

  it("shows a building state while the demo is generating", async () => {
    studio(poc({ status: "generating", latest_version: null, version_count: 0 }));
    renderApp("/startups/s1/demo");
    expect(await screen.findByRole("heading", { name: /building your demo/i })).toBeInTheDocument();
  });

  it("shows the draft, its checks and the version history", async () => {
    studio(poc());
    renderApp("/startups/s1/demo");
    expect(await screen.findByText(/version 2 of 2/i)).toBeInTheDocument();
    expect(screen.getByText("Draft")).toBeInTheDocument();
    const history = within(await screen.findByRole("region", { name: /version history/i }));
    expect(await history.findByText("Version 1")).toBeInTheDocument();
    expect(history.getByRole("button", { name: /undo last change/i })).toBeInTheDocument();
  });

  it("publishes the latest version as the owner and sends the acknowledgement", async () => {
    const api = studio(poc(), { "POST /pocs/p1/versions/2/publish": { body: { poc_id: "p1", status: "live", live_version: 2, public_url: "https://demo.example/p1", published_at: "2026-12-09T10:00:00Z" } } });
    const user = userEvent.setup();
    renderApp("/startups/s1/demo");
    await user.click(await screen.findByRole("checkbox", { name: /publish even if the checks show warnings/i }));
    await user.click(await screen.findByRole("button", { name: /publish version 2/i }));
    await waitFor(() => expect(api.find("POST", "/pocs/p1/versions/2/publish")).toHaveLength(1));
    expect(api.find("POST", "/pocs/p1/versions/2/publish")[0]!.body).toEqual({ acknowledge_soft_failures: true });
  });

  it("lists the failed checks when publishing is refused", async () => {
    studio(poc(), { "POST /pocs/p1/versions/2/publish": err(422, "poc_check_failed", "Fix hard check failures.", { fix_before_publishing: [{ message: "Page 3 has no title" }] }) });
    const user = userEvent.setup();
    renderApp("/startups/s1/demo");
    await user.click(await screen.findByRole("button", { name: /publish version 2/i }));
    expect(await screen.findByText(/fix the failed checks before publishing/i)).toBeInTheDocument();
    expect(screen.getByText("Page 3 has no title")).toBeInTheDocument();
  });

  it("hides owner actions from an editor", async () => {
    studio(poc(), {}, [{ ...members[0]!, user_id: "u9" }, { ...members[1]!, user_id: ME_ID }]);
    renderApp("/startups/s1/demo");
    expect(await screen.findByText(/only the startup owner can check, publish or unpublish/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /publish version/i })).toBeNull();
    expect(screen.queryByRole("form", { name: /invite an editor/i })).toBeNull();
  });

  it("unpublishes a live demo", async () => {
    const api = studio(poc({ status: "live", live_version: 2, public_url: "https://demo.example/p1", published_at: "2026-12-09T10:00:00Z" }), { "DELETE /pocs/p1/live": { body: { status: "unpublished" } } });
    const user = userEvent.setup();
    renderApp("/startups/s1/demo");
    expect(await screen.findByRole("link", { name: "https://demo.example/p1" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^unpublish$/i }));
    await waitFor(() => expect(api.find("DELETE", "/pocs/p1/live")).toHaveLength(1));
  });

  it("saves a colour and name change as visual patches against the latest version", async () => {
    const api = studio(poc(), { "POST /pocs/p1/edits/visual": { status: 201, body: detail(3) } });
    const user = userEvent.setup();
    renderApp("/startups/s1/demo");
    const name = await screen.findByLabelText("Product name");
    await user.clear(name);
    await user.type(name, "LedgerMesh Pro");
    await user.click(screen.getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(api.find("POST", "/pocs/p1/edits/visual")).toHaveLength(1));
    expect(api.find("POST", "/pocs/p1/edits/visual")[0]!.body).toEqual({ base_version: 2, patch: [{ op: "replace", path: "/branding/product_name", value: "LedgerMesh Pro" }] });
  });

  it("previews an AI edit and only applies it when accepted", async () => {
    const api = studio(poc(), {
      "POST /pocs/p1/edits/chat": { status: 201, body: { preview_id: "pv1", patch: [{ op: "replace", path: "/pages/0/title", value: "Overview" }], diff: [], summary: "Renames the first page to Overview.", preview_url: "https://preview.example/pv1", expires_at: "2026-12-09T11:00:00Z", base_version: 2, check_report: null } },
      "POST /pocs/p1/edits/chat/pv1/accept": { status: 201, body: detail(3) },
    });
    const user = userEvent.setup();
    renderApp("/startups/s1/demo");
    await user.type(await screen.findByLabelText(/what should change/i), "Rename the first page to Overview");
    await user.click(screen.getByRole("button", { name: /preview the change/i }));
    const proposal = within(await screen.findByRole("region", { name: /proposed change/i }));
    expect(proposal.getByText("Renames the first page to Overview.")).toBeInTheDocument();
    expect(api.find("POST", "/pocs/p1/edits/chat/pv1/accept")).toHaveLength(0);
    await user.click(proposal.getByRole("button", { name: /accept change/i }));
    await waitFor(() => expect(api.find("POST", "/pocs/p1/edits/chat/pv1/accept")).toHaveLength(1));
    expect(await screen.findByText(/applied as a new version/i)).toBeInTheDocument();
  });

  it("shows a quota refusal for AI edits", async () => {
    studio(poc(), { "POST /pocs/p1/edits/chat": err(429, "poc_quota_exceeded", "Quota.") });
    const user = userEvent.setup();
    renderApp("/startups/s1/demo");
    await user.type(await screen.findByLabelText(/what should change/i), "Make it blue");
    await user.click(screen.getByRole("button", { name: /preview the change/i }));
    expect(await screen.findByText(/used this month's ai edits/i)).toBeInTheDocument();
  });

  it("invites an editor, and the owner can remove one", async () => {
    const api = studio(poc(), {
      "POST /startups/s1/members": { status: 202, body: { message: "Invitation sent." } },
      "DELETE /startups/s1/members/u7": { status: 204, body: null },
    });
    const user = userEvent.setup();
    renderApp("/startups/s1/demo");
    await user.type(await screen.findByLabelText(/invite an editor by email/i), "new@ledgermesh.ai");
    await user.click(screen.getByRole("button", { name: /send invite/i }));
    expect(await screen.findByText("Invitation sent.")).toBeInTheDocument();
    expect(api.find("POST", "/startups/s1/members")[0]!.body).toEqual({ email: "new@ledgermesh.ai" });
    await user.click(screen.getByRole("button", { name: /remove sam editor/i }));
    await waitFor(() => expect(api.find("DELETE", "/startups/s1/members/u7")).toHaveLength(1));
  });

  it("explains a taken-down demo and offers no editing", async () => {
    studio(poc({ status: "taken_down", takedown_reason: "Violates the demo policy." }));
    renderApp("/startups/s1/demo");
    expect(await screen.findByText(/this demo was taken down/i)).toBeInTheDocument();
    expect(screen.getByText("Violates the demo policy.")).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: /brand edits/i })).toBeNull();
  });
});
