import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, sessionHooks } from "@/lib/api";
import { err, mockApi, me } from "@/test/utils";
import { useAuthStore } from "@/stores/auth";

beforeEach(() => {
  useAuthStore.getState().clear();
  vi.unstubAllGlobals();
});

describe("api client", () => {
  it("sends X-Client web, a request id and cookies, and the bearer token from memory", async () => {
    const m = mockApi({ "GET /auth/me": { body: me() } });
    useAuthStore.getState().setSession("tok-123", me());
    await api("/auth/me");
    const call = m.calls[0];
    expect(call.headers.get("X-Client")).toBe("web");
    expect(call.headers.get("X-Request-ID")).toBeTruthy();
    expect(call.headers.get("Authorization")).toBe("Bearer tok-123");
    expect(call.init.credentials).toBe("include");
  });

  it("never writes the access token to browser storage", async () => {
    useAuthStore.getState().setSession("tok-secret", me());
    expect(JSON.stringify({ ...localStorage })).not.toContain("tok-secret");
    expect(JSON.stringify({ ...sessionStorage })).not.toContain("tok-secret");
  });

  it("turns the error envelope into an ApiError with field errors and retry_after", async () => {
    mockApi({ "POST /auth/register": { ...err(429, "rate_limited", "Too many requests.", { retry_after: 7 }), headers: { "Retry-After": "7" } } });
    await expect(api("/auth/register", { method: "POST", body: {}, auth: false })).rejects.toMatchObject({ code: "rate_limited", status: 429, retryAfterS: 7 });
    mockApi({ "POST /auth/register": err(400, "weak_password", "This password is too common.", { fields: { password: ["This password is too common."] } }) });
    const e = (await api("/auth/register", { method: "POST", body: {}, auth: false }).catch((x) => x)) as ApiError;
    expect(e.fieldErrors.password).toEqual(["This password is too common."]);
  });

  it("reports an unreachable server as network_error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(api("/config", { auth: false })).rejects.toMatchObject({ code: "network_error", status: 0 });
  });

  it("refreshes once on token_expired and retries the call", async () => {
    let first = true;
    const m = mockApi({
      "GET /auth/me": () => (first ? ((first = false), err(401, "token_expired", "Your access token has expired.")) : { body: me() }),
      "POST /auth/token/refresh": { body: { access_token: "tok-new", token_type: "Bearer", expires_in: 900, user: me() } },
    });
    useAuthStore.getState().setSession("tok-old", me());
    sessionHooks.refresh = async () => {
      const r = await api<{ access_token: string }>("/auth/token/refresh", { method: "POST", auth: false });
      useAuthStore.getState().setAccessToken(r.access_token);
      return true;
    };
    await api("/auth/me");
    expect(m.find("POST", "/auth/token/refresh")).toHaveLength(1);
    expect(m.find("GET", "/auth/me")[1].headers.get("Authorization")).toBe("Bearer tok-new");
  });

  it("shares one refresh between concurrent expired calls (the refresh token rotates)", async () => {
    const seen = new Set<string>();
    const m = mockApi({
      "GET /auth/me": ({ headers }) => (headers.get("Authorization") === "Bearer tok-new" ? { body: me() } : err(401, "token_expired", "expired")),
      "GET /auth/sessions": ({ headers }) => (headers.get("Authorization") === "Bearer tok-new" ? { body: { results: [], next_cursor: null } } : err(401, "token_expired", "expired")),
      "POST /auth/token/refresh": () => (seen.add("x"), { body: { access_token: "tok-new" } }),
    });
    useAuthStore.getState().setSession("tok-old", me());
    sessionHooks.refresh = async () => {
      const r = await api<{ access_token: string }>("/auth/token/refresh", { method: "POST", auth: false });
      useAuthStore.getState().setAccessToken(r.access_token);
      return true;
    };
    await Promise.all([api("/auth/me"), api("/auth/sessions")]);
    expect(m.find("POST", "/auth/token/refresh")).toHaveLength(1);
  });
});
