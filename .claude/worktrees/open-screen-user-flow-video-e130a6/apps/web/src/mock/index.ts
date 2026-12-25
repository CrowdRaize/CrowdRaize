/**
 * Development-only mock backend. `VITE_MOCK=true npm run dev` replaces `fetch` for `/api/v1/*` with stateful
 * in-memory fixtures so every screen, deep link, mutation, and callback works without a running backend.
 * Pick the role with `?as=founder`, `?as=investor`, `?as=admin`, or `?as=engineer`. Never imported in production builds.
 */
import { ROLES, createMockState, type MockRole } from "./fixtures";
import { handleMockRequest } from "./routes";

function currentRole(): MockRole {
  const asked = new URLSearchParams(window.location.search).get("as");
  if (asked && (ROLES as readonly string[]).includes(asked)) localStorage.setItem("mock_role", asked);
  const saved = localStorage.getItem("mock_role");
  return (ROLES as readonly string[]).includes(saved ?? "") ? (saved as MockRole) : "founder";
}

const json = (status: number, body: unknown) =>
  status === 204
    ? new Response(null, { status: 204 })
    : new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

export function createMockHandler(initialRole: MockRole = "founder", delayMs = 0) {
  const state = createMockState(initialRole);
  return async (input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> => {
    const url = new URL(typeof input === "string" || input instanceof URL ? String(input) : input.url, window.location.origin);
    const path = url.pathname.replace(/^\/api\/v1/, "");
    const method = (init.method ?? "GET").toUpperCase();
    if (delayMs > 0) await new Promise((r) => setTimeout(r, delayMs));
    const res = handleMockRequest(state, method, path, url.searchParams, init.body);
    return json(res.status, res.body);
  };
}

export function installMockApi(): void {
  const role = currentRole();
  const real = window.fetch.bind(window);
  const handle = createMockHandler(role, 120);
  window.fetch = async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = new URL(typeof input === "string" || input instanceof URL ? String(input) : input.url, window.location.origin);
    if (!url.pathname.startsWith("/api/v1")) return real(input, init);
    return handle(input, init);
  };
  console.info(`[mock] API mocked, signed in as ${role}. Switch with ?as=founder|investor|admin|engineer`);
}
