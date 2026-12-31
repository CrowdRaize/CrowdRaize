import { render } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { vi } from "vitest";
import { routes } from "@/app/router";
import { resetSessionForTests } from "@/lib/session";
import { type Me, useAuthStore } from "@/stores/auth";

/** `raw` is sent as is, for example a `text/event-stream` body. */
export type Reply = { status?: number; body?: unknown; raw?: BodyInit; headers?: Record<string, string> };
export type Handler = Reply | ((req: { body: Record<string, unknown>; headers: Headers }) => Reply);
export type Call = { method: string; path: string; search: URLSearchParams; body: Record<string, unknown>; headers: Headers; init: RequestInit };

export const err = (status: number, code: string, message: string, details: Record<string, unknown> = {}): Reply => ({
  status,
  body: { error: { code, message, details, request_id: "req-test" } },
});

export const me = (over: Partial<Me> = {}): Me => ({
  id: "u1",
  email: "elena@ledgermesh.ai",
  full_name: "Elena Rostova",
  role: "founder",
  status: "active",
  country: null,
  email_verified_at: "2026-12-01T00:00:00Z",
  next_step: null,
  has_password: true,
  ...over,
});

export const tokens = (user: Me) => ({ access_token: "access-1", token_type: "Bearer", expires_in: 900, user });

export const CONFIG = {
  product_name: "CrowdRaise",
  api_version: "v1",
  provider_modes: {},
  payment_provider: "fake",
  support_email: null,
  features: { ai_budget_level: "normal", ai_paused_until: null, social_providers: [] },
  texts: {
    ai_generated_label: "AI-generated — assistance only, not financial/legal advice",
    ai_info_disclaimer: "AI output is informational only and is not investment advice.",
    legal_disclaimer: "This is an informational draft, not legal advice. Review it with a qualified lawyer before signing.",
  },
};

/** Replaces `fetch`. Keys look like `POST /auth/login`. Unlisted calls fail the test loudly. */
export function mockApi(handlers: Record<string, Handler>) {
  const calls: Call[] = [];
  const all: Record<string, Handler> = {
    "POST /auth/token/refresh": err(401, "invalid_refresh_token", "Sign in again."),
    "GET /config": { body: CONFIG },
    "GET /notifications/unread-count": { body: { count: 0 } },
    // A founder lands on the dashboard at /app; by default it is the empty one (no startups yet).
    "GET /dashboards/founder": { body: { as_of: "2026-12-08T10:00:00Z", metrics: {}, startups: [], contracts: [], milestones_timeline: [], funding_series: [], activity: [] } },
    "GET /dashboards/investor": { body: { as_of: "2026-12-08T10:00:00Z", metrics: { deployed: {}, released: {}, held_balance: {}, fees_paid: {}, refunded: {}, total_returns: {}, roi_pct: {}, committed: {}, startups_count: 0, active_contracts: 0, deals: {}, active_deals: 0, awaiting_my_review: 0 }, portfolio_health: { worst: "unknown", counts: {} }, investments: [] } },
    ...handlers,
  };
  const fn = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = new URL(String(input));
    const path = url.pathname.replace("/api/v1", "");
    const method = (init.method ?? "GET").toUpperCase();
    const headers = new Headers(init.headers);
    const body = typeof init.body === "string" ? (JSON.parse(init.body) as Record<string, unknown>) : {}; // FormData (direct storage uploads) is not JSON
    calls.push({ method, path, search: url.searchParams, body, headers, init });
    const h = all[`${method} ${path}`];
    if (!h) throw new Error(`Unmocked request: ${method} ${path}`);
    const r = typeof h === "function" ? h({ body, headers }) : h;
    const status = r.status ?? 200;
    return new Response(status === 204 ? null : (r.raw ?? JSON.stringify(r.body ?? {})), { status, headers: { "Content-Type": "application/json", ...r.headers } });
  });
  vi.stubGlobal("fetch", fn);
  return { calls, find: (method: string, path: string) => calls.filter((c) => c.method === method && c.path === path) };
}

export function resetApp() {
  useAuthStore.getState().clear();
  useAuthStore.setState({ bootstrapped: false });
  resetSessionForTests();
}

export function renderApp(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const utils = render(<RouterProvider router={router} />);
  return { router, ...utils };
}
