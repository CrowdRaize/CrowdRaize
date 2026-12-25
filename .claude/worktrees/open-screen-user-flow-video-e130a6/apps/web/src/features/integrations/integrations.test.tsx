import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { err, me, mockApi, renderApp, resetApp, tokens } from "@/test/utils";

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
const investor = { "POST /auth/token/refresh": { body: tokens(me({ role: "investor" })) } };

const startupSummary = {
  id: "s1",
  name: "LedgerMesh AI",
  status: "draft",
  next_action: "continue_pitch",
};

const jiraConnection = (over: Record<string, unknown> = {}) => ({
  id: "int-jira-1",
  startup_id: "s1",
  provider: "jira",
  status: "connected",
  account_name: "LedgerMesh Site",
  account_ref: "cloud-1",
  scopes: ["read:jira-work"],
  resources: [{ id: "p1", name: "Project One", type: "project" }],
  last_synced_at: "2026-12-16T01:00:00Z",
  last_error: "",
  consecutive_failures: 0,
  created_at: "2026-12-15T00:00:00Z",
  updated_at: "2026-12-16T01:00:00Z",
  ...over,
});

describe("IntegrationsPage", () => {
  it("starts OAuth for Jira and Notion when disconnected", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    const api = mockApi({
      ...founder,
      "GET /startups/s1": { body: startupSummary },
      "GET /integrations/connections": { body: { results: [], next_cursor: null } },
      "POST /integrations/oauth/start": { body: { authorize_url: "https://fake.example/jira/authorize?state=abc" } },
    });

    renderApp("/startups/s1/integrations");
    const jiraCard = await screen.findByTestId("integration-card-jira");
    expect(within(jiraCard).getByText("Not connected")).toBeInTheDocument();

    await userEvent.click(within(jiraCard).getByRole("button", { name: /connect jira/i }));
    expect(api.find("POST", "/integrations/oauth/start")[0]?.body).toEqual({
      provider: "jira",
      startup_id: "s1",
    });
    expect(assign).toHaveBeenCalledWith("https://fake.example/jira/authorize?state=abc");
  });

  it("handles OAuth callback redirect and displays success and error banners", async () => {
    mockApi({
      ...founder,
      "GET /startups/s1": { body: startupSummary },
      "GET /integrations/connections": { body: { results: [jiraConnection()], next_cursor: null } },
      "GET /integrations/connections/int-jira-1/resources": {
        body: { results: [{ id: "p1", name: "Project One", type: "project", selected: true }], next_cursor: null },
      },
    });

    renderApp("/startups/s1/integrations/callback?provider=jira&status=connected");
    expect(await screen.findByText(/jira connected/i)).toBeInTheDocument();

    resetApp();
    renderApp("/startups/s1/integrations?provider=notion&status=error&reason=access_denied");
    expect(await screen.findByRole("alert")).toHaveTextContent(/notion connection failed/i);
    expect(screen.getByRole("alert")).toHaveTextContent(/cancelled the authorization request/i);
  });

  it("loads resources, saves selection, triggers sync, and disconnects", async () => {
    const api = mockApi({
      ...founder,
      "GET /startups/s1": { body: startupSummary },
      "GET /integrations/connections": { body: { results: [jiraConnection()], next_cursor: null } },
      "GET /integrations/connections/int-jira-1/resources": {
        body: {
          results: [
            { id: "p1", name: "Project One", type: "project", selected: true },
            { id: "p2", name: "Project Two", type: "project", selected: false },
          ],
          next_cursor: null,
        },
      },
      "PUT /integrations/connections/int-jira-1/resources": {
        body: jiraConnection({
          resources: [
            { id: "p1", name: "Project One", type: "project" },
            { id: "p2", name: "Project Two", type: "project" },
          ],
        }),
      },
      "POST /integrations/connections/int-jira-1/sync": { status: 202, body: { status: "queued" } },
      "DELETE /integrations/connections/int-jira-1": { status: 204 },
    });

    renderApp("/startups/s1/integrations");
    const jiraCard = await screen.findByTestId("integration-card-jira");
    const p2Checkbox = await within(jiraCard).findByRole("checkbox", { name: /project two/i });
    await userEvent.click(p2Checkbox);
    await userEvent.click(within(jiraCard).getByRole("button", { name: /save selection/i }));

    expect(api.find("PUT", "/integrations/connections/int-jira-1/resources")[0]?.body).toEqual({
      resource_ids: ["p1", "p2"],
    });
    expect(await within(jiraCard).findByText(/saved 2 resources for jira/i)).toBeInTheDocument();

    await userEvent.click(within(jiraCard).getByRole("button", { name: /sync now/i }));
    expect(api.find("POST", "/integrations/connections/int-jira-1/sync")).toHaveLength(1);
    expect(await within(jiraCard).findByText(/jira sync queued/i)).toBeInTheDocument();

    await userEvent.click(within(jiraCard).getByRole("button", { name: /disconnect/i }));
    expect(api.find("DELETE", "/integrations/connections/int-jira-1")).toHaveLength(1);
    expect(await within(jiraCard).findByText(/jira disconnected/i)).toBeInTheDocument();
  });

  it("displays error state with last_error and consecutive failures", async () => {
    mockApi({
      ...founder,
      "GET /startups/s1": { body: startupSummary },
      "GET /integrations/connections": {
        body: {
          results: [
            jiraConnection({
              status: "error",
              last_error: "Token revoked in Atlassian.",
              consecutive_failures: 3,
            }),
          ],
          next_cursor: null,
        },
      },
    });

    renderApp("/startups/s1/integrations");
    const jiraCard = await screen.findByTestId("integration-card-jira");
    expect(within(jiraCard).getByText("Needs attention")).toBeInTheDocument();
    expect(within(jiraCard).getByText(/token revoked in atlassian/i)).toBeInTheDocument();
    expect(within(jiraCard).getByText(/3 consecutive failures/i)).toBeInTheDocument();
    expect(within(jiraCard).getByRole("button", { name: /reconnect jira/i })).toBeInTheDocument();
  });

  it("shows rate limit error when sync is throttled", async () => {
    mockApi({
      ...founder,
      "GET /startups/s1": { body: startupSummary },
      "GET /integrations/connections": { body: { results: [jiraConnection()], next_cursor: null } },
      "GET /integrations/connections/int-jira-1/resources": {
        body: { results: [{ id: "p1", name: "Project One", type: "project", selected: true }], next_cursor: null },
      },
      "POST /integrations/connections/int-jira-1/sync": err(429, "rate_limited", "You can sync once a minute."),
    });

    renderApp("/startups/s1/integrations");
    const jiraCard = await screen.findByTestId("integration-card-jira");
    await userEvent.click(within(jiraCard).getByRole("button", { name: /sync now/i }));
    expect(await within(jiraCard).findByText(/you can sync once a minute/i)).toBeInTheDocument();
  });
});

describe("StartupProgressPage", () => {
  const fullProgress = {
    startup_id: "s1",
    indicator: "on_track",
    fetched_at: "2026-12-16T01:30:00Z",
    stale: false,
    connections: { jira: "connected", notion: "connected" },
    jira: {
      sprint_name: "Sprint 4",
      sprint_start: "2026-12-01T00:00:00Z",
      sprint_end: "2026-12-20T00:00:00Z",
      completion_pct: "65.0",
      completion_basis: "points",
      velocity: [
        { sprint: "Sprint 2", points: 20 },
        { sprint: "Sprint 3", points: 24 },
      ],
      open_issues: 5,
      blockers: [{ key: "LM-14", summary: "Waiting on SOC 2 vendor questionnaire" }],
      recent_issues: [
        {
          key: "LM-18",
          summary: "Wire ACH webhook signature check",
          status: "In Progress",
          assignee_name: "Elena Rostova",
          updated_at: "2026-12-16T01:00:00Z",
          url: "https://ledgermesh.atlassian.net/browse/LM-18",
        },
      ],
    },
    notion: {
      page_count: 12,
      pages_by_status: { "In progress": 4, Done: 8 },
      milestone_notes: [
        { title: "Q4 Security Audit Prep", status: "In progress", updated_at: "2026-12-15T18:00:00Z" },
      ],
    },
  };

  it("renders Jira and Notion progress data and live updates for an investor", async () => {
    const api = mockApi({
      ...investor,
      "GET /startups/s1/progress": { body: fullProgress },
      "GET /startups/s1/progress/live": { body: { ok: true, expires_in: 300 } },
    });

    renderApp("/startups/s1/progress");
    expect(await screen.findByText("Sprint 4")).toBeInTheDocument();
    expect(screen.getByText("65.0%")).toBeInTheDocument();
    expect(screen.getByText(/5 open issues/i)).toBeInTheDocument();
    expect(screen.getByText("LM-14")).toBeInTheDocument();
    expect(screen.getByText("Wire ACH webhook signature check")).toBeInTheDocument();
    expect(screen.getByText("12 pages")).toBeInTheDocument();
    expect(screen.getByText("Q4 Security Audit Prep")).toBeInTheDocument();
    expect(screen.getByText("On track")).toBeInTheDocument();

    expect(api.find("GET", "/startups/s1/progress/live")).toHaveLength(1);
    const before = api.find("GET", "/startups/s1/progress").length;
    act(() =>
      FakeSocket.all
        .find((s) => s.url.includes("/ws/progress:s1"))!
        .push("progress.updated", { startup_id: "s1" }),
    );
    await vi.waitFor(() => expect(api.find("GET", "/startups/s1/progress").length).toBeGreaterThan(before));
  });

  it("renders honest empty state with integrations CTA for founders and without CTA for investors", async () => {
    const emptyProgress = {
      startup_id: "s1",
      indicator: "unknown",
      fetched_at: null,
      stale: false,
      connections: { jira: null, notion: null },
      jira: null,
      notion: null,
    };

    mockApi({
      ...founder,
      "GET /startups/s1/progress": { body: emptyProgress },
      "GET /startups/s1/progress/live": { body: { ok: true, expires_in: 300 } },
    });

    renderApp("/startups/s1/progress");
    expect(await screen.findByText(/no workspace progress synced yet/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /connect jira or notion/i })).toHaveAttribute(
      "href",
      "/startups/s1/integrations",
    );

    resetApp();
    mockApi({
      ...investor,
      "GET /startups/s1/progress": { body: emptyProgress },
      "GET /startups/s1/progress/live": { body: { ok: true, expires_in: 300 } },
    });

    renderApp("/startups/s1/progress");
    expect(await screen.findByText(/no workspace progress synced yet/i)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /connect jira or notion/i })).not.toBeInTheDocument();
  });
});
