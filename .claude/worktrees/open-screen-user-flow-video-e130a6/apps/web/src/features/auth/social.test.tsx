import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAuthStore } from "@/stores/auth";
import { CONFIG, err, me, mockApi, renderApp, resetApp, tokens } from "@/test/utils";
import { challengeFor, nav } from "./social";

const configWith = (modes: Record<string, string>, providers = ["google", "linkedin"]) => ({
  body: { ...CONFIG, provider_modes: modes, features: { ...CONFIG.features, social_providers: providers } },
});
const FAKE = configWith({ oauth_google: "fake", oauth_linkedin: "fake" });
const NEW_PERSON = { needs_role: true, signup_token: "signup-1", email: "grace@example.com", full_name: "Grace Hopper" };

beforeEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  // Developer OAuth credentials must not change which providers tests consider configured.
  vi.stubEnv("VITE_GOOGLE_CLIENT_ID", "");
  vi.stubEnv("VITE_LINKEDIN_CLIENT_ID", "");
  resetApp();
  sessionStorage.clear();
});
afterEach(() => {
  nav.go = (url: string) => window.location.assign(url);
});

/** Follows the page's own redirects inside the test router instead of leaving the app. */
const followRedirects = (router: { navigate: (to: string) => Promise<void> }) => {
  nav.go = (url: string) => void router.navigate(url);
};

describe("social buttons", () => {
  it("shows nothing when no provider is offered", async () => {
    mockApi({});
    renderApp("/login");
    await screen.findByLabelText(/work email/i);
    expect(screen.queryByRole("button", { name: /continue with/i })).not.toBeInTheDocument();
  });

  it("offers both providers on sign in and on sign up", async () => {
    mockApi({ "GET /config": FAKE });
    const first = renderApp("/login");
    expect(await screen.findByRole("button", { name: /continue with google/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /continue with linkedin/i })).toBeInTheDocument();
    first.unmount();
    renderApp("/register");
    expect(await screen.findByRole("button", { name: /continue with google/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /continue with linkedin/i })).toBeInTheDocument();
  });

  it("hides a real provider that has no client id in this build, and offers it once it has one", async () => {
    mockApi({ "GET /config": configWith({ oauth_google: "real", oauth_linkedin: "real" }) });
    const first = renderApp("/login");
    await screen.findByLabelText(/work email/i);
    expect(screen.queryByRole("button", { name: /continue with google/i })).not.toBeInTheDocument();
    first.unmount();
    vi.stubEnv("VITE_GOOGLE_CLIENT_ID", "google-client");
    renderApp("/login");
    expect(await screen.findByRole("button", { name: /continue with google/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /continue with linkedin/i })).not.toBeInTheDocument();
  });

  it("is not offered on the admin sign-in", async () => {
    mockApi({ "GET /config": FAKE });
    renderApp("/admin/login");
    await screen.findByLabelText(/work email/i);
    expect(screen.queryByRole("button", { name: /continue with/i })).not.toBeInTheDocument();
  });

  it.each([
    ["google", "VITE_GOOGLE_CLIENT_ID", "https://accounts.google.com/o/oauth2/v2/auth", "openid email profile"],
    ["linkedin", "VITE_LINKEDIN_CLIENT_ID", "https://www.linkedin.com/oauth/v2/authorization", "openid profile email"],
  ])("sends %s the PKCE challenge, state and nonce, and keeps the verifier in this tab only", async (provider, envKey, endpoint, scope) => {
    vi.stubEnv(envKey, `${provider}-client`);
    mockApi({ "GET /config": configWith({ [`oauth_${provider}`]: "real" }, [provider]) });
    const go = vi.fn();
    nav.go = go;
    const user = userEvent.setup();
    renderApp("/login");
    await user.click(await screen.findByRole("button", { name: new RegExp(`continue with ${provider}`, "i") }));
    await waitFor(() => expect(go).toHaveBeenCalled());
    const url = new URL(go.mock.calls[0][0] as string);
    expect(url.origin + url.pathname).toBe(endpoint);
    expect(url.searchParams.get("client_id")).toBe(`${provider}-client`);
    expect(url.searchParams.get("scope")).toBe(scope);
    expect(url.searchParams.get("response_type")).toBe("code");
    expect(url.searchParams.get("redirect_uri")).toBe(`${window.location.origin}/auth/callback/${provider}`);
    expect(url.searchParams.get("code_challenge_method")).toBe("S256");
    const stored = JSON.parse(sessionStorage.getItem("cr_social_flow") ?? "{}") as { verifier: string; state: string; nonce: string };
    expect(url.searchParams.get("code_challenge")).toBe(await challengeFor(stored.verifier));
    expect(url.searchParams.get("state")).toBe(stored.state);
    expect(url.searchParams.get("nonce")).toBe(stored.nonce);
    expect(stored.verifier.length).toBeGreaterThanOrEqual(43);
    expect(JSON.stringify({ ...localStorage })).not.toContain(stored.verifier);
  });

  it("computes the RFC 7636 example challenge", async () => {
    expect(await challengeFor("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk")).toBe("E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM");
  });

  it.each([
    ["/login", "google", "focus"],
    ["/register", "linkedin", "pageshow"],
  ])("resets a pending %s attempt when returning via %s provider navigation (%s)", async (path, provider, event) => {
    vi.stubEnv("VITE_GOOGLE_CLIENT_ID", "google-client");
    vi.stubEnv("VITE_LINKEDIN_CLIENT_ID", "linkedin-client");
    mockApi({ "GET /config": configWith({ oauth_google: "real", oauth_linkedin: "real" }) });
    const go = vi.fn();
    nav.go = go;
    const user = userEvent.setup();
    renderApp(path);
    const name = new RegExp(`continue with ${provider}`, "i");
    await user.click(await screen.findByRole("button", { name }));
    await waitFor(() => expect(go).toHaveBeenCalledTimes(1));
    const firstState = new URL(go.mock.calls[0][0]).searchParams.get("state");
    fireEvent(window, event === "focus" ? new Event("focus") : new PageTransitionEvent("pageshow", { persisted: true }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/interrupted/i);
    expect(sessionStorage.getItem("cr_social_flow")).toBeNull();
    await user.click(screen.getByRole("button", { name }));
    await waitFor(() => expect(go).toHaveBeenCalledTimes(2));
    expect(new URL(go.mock.calls[1][0]).searchParams.get("state")).not.toBe(firstState);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("social sign-in", () => {
  it("signs a known person in through the test provider and lands on /app", async () => {
    const m = mockApi({ "GET /config": FAKE, "POST /auth/social/google": { body: tokens(me()) } });
    const user = userEvent.setup();
    const { router } = renderApp("/login");
    followRedirects(router);
    await user.click(await screen.findByRole("button", { name: /continue with google/i }));
    await user.type(await screen.findByLabelText(/^email$/i), "Elena@LedgerMesh.ai");
    await user.type(screen.getByLabelText(/^name$/i), "Elena Rostova");
    await user.click(screen.getByRole("button", { name: /^continue$/i }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/app"));
    const call = m.find("POST", "/auth/social/google")[0];
    expect(call.body.code).toBe("fake:google-elenaledgermeshai:elena@ledgermesh.ai:1:Elena Rostova");
    expect(call.body.redirect_uri).toBe(`${window.location.origin}/auth/callback/google`);
    expect(String(call.body.code_verifier).length).toBeGreaterThanOrEqual(43);
    expect(useAuthStore.getState().accessToken).toBe("access-1");
    expect(sessionStorage.getItem("cr_social_flow")).toBeNull();
  });

  it("returns to the page that asked for the sign-in", async () => {
    mockApi({ "GET /config": FAKE, "POST /auth/social/google": { body: tokens(me()) } });
    const user = userEvent.setup();
    const { router } = renderApp("/login?next=%2Fdeals");
    followRedirects(router);
    await user.click(await screen.findByRole("button", { name: /continue with google/i }));
    await user.type(await screen.findByLabelText(/^email$/i), "elena@ledgermesh.ai");
    await user.click(screen.getByRole("button", { name: /^continue$/i }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/deals"));
  });

  it("asks a first-time person to confirm name and terms, then goes on to choose a role", async () => {
    const created = tokens(me({ role: "unassigned", status: "pending_onboarding", next_step: "choose_role" }));
    const m = mockApi({ "GET /config": FAKE, "POST /auth/social/linkedin": { body: NEW_PERSON }, "POST /auth/social/complete-role": { body: created } });
    const user = userEvent.setup();
    const { router } = renderApp("/register");
    followRedirects(router);
    await user.click(await screen.findByRole("button", { name: /continue with linkedin/i }));
    await user.type(await screen.findByLabelText(/^email$/i), "grace@example.com");
    await user.click(screen.getByRole("button", { name: /^continue$/i }));
    expect(await screen.findByText("grace@example.com")).toBeInTheDocument();
    const create = screen.getByRole("button", { name: /create account and continue/i });
    expect(create).toBeDisabled(); // terms first
    const name = screen.getByLabelText(/full legal name/i);
    expect(name).toHaveValue("Grace Hopper");
    await user.clear(name);
    await user.type(name, "Grace B. Hopper");
    await user.click(screen.getByRole("checkbox"));
    await user.click(create);
    await waitFor(() => expect(router.state.location.pathname).toBe("/choose-role"));
    expect(m.find("POST", "/auth/social/complete-role")[0].body).toEqual({ signup_token: "signup-1", full_name: "Grace B. Hopper" });
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("signup-1");
  });

  it("shows the server's reason when the provider's email is not verified", async () => {
    mockApi({ "GET /config": FAKE, "POST /auth/social/google": err(400, "social_email_unverified", "Your Google email isn't verified. Verify it there, or sign up with email and password.") });
    const user = userEvent.setup();
    const { router } = renderApp("/login");
    followRedirects(router);
    await user.click(await screen.findByRole("button", { name: /continue with google/i }));
    await user.type(await screen.findByLabelText(/^email$/i), "a@b.co");
    await user.click(screen.getByRole("button", { name: /^continue$/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Your Google email isn't verified.");
    expect(screen.getByRole("link", { name: /back to sign in/i })).toBeInTheDocument();
  });

  it("tells an admin to use the password and authenticator", async () => {
    mockApi({ "GET /config": FAKE, "POST /auth/social/google": err(403, "admin_password_only", "Admin accounts sign in with a password and an authenticator code.") });
    const user = userEvent.setup();
    const { router } = renderApp("/login");
    followRedirects(router);
    await user.click(await screen.findByRole("button", { name: /continue with google/i }));
    await user.type(await screen.findByLabelText(/^email$/i), "admin@crowdraise.app");
    await user.click(screen.getByRole("button", { name: /^continue$/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/authenticator/i);
  });

  it("says so when the provider is down", async () => {
    mockApi({ "GET /config": FAKE, "POST /auth/social/google": err(503, "provider_unavailable", "Google is unavailable.") });
    const user = userEvent.setup();
    const { router } = renderApp("/login");
    followRedirects(router);
    await user.click(await screen.findByRole("button", { name: /continue with google/i }));
    await user.type(await screen.findByLabelText(/^email$/i), "a@b.co");
    await user.click(screen.getByRole("button", { name: /^continue$/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/not responding/i);
  });

  it.each([
    ["/login?next=%2Fdeals", "google"],
    ["/register", "linkedin"],
  ])("returns a denied attempt to %s (%s)", async (path, provider) => {
    const m = mockApi({ "GET /config": FAKE });
    const user = userEvent.setup();
    const { router } = renderApp(path);
    followRedirects(router);
    const name = new RegExp(`continue with ${provider}`, "i");
    await user.click(await screen.findByRole("button", { name }));
    await user.click(await screen.findByRole("button", { name: /cancel/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/cancelled/i);
    expect(router.state.location.pathname + router.state.location.search).toBe(path);
    expect(screen.getByRole("button", { name })).toBeEnabled();
    expect(m.find("POST", `/auth/social/${provider}`)).toHaveLength(0);
  });
});

describe("callback safety", () => {
  it("rejects a return without a matching state and never calls the API", async () => {
    const m = mockApi({});
    sessionStorage.setItem("cr_social_flow", JSON.stringify({ provider: "google", state: "right", verifier: "v".repeat(50), nonce: "n", next: null, createdAt: Date.now() }));
    renderApp("/auth/callback/google?code=abc&state=wrong");
    expect(await screen.findByRole("alert")).toHaveTextContent(/invalid or has expired/i);
    expect(m.find("POST", "/auth/social/google")).toHaveLength(0);
    expect(sessionStorage.getItem("cr_social_flow")).toBeNull();
  });

  it("rejects a return when this tab never started a sign-in", async () => {
    const m = mockApi({});
    renderApp("/auth/callback/google?code=abc&state=anything");
    expect(await screen.findByRole("alert")).toHaveTextContent(/invalid or has expired/i);
    expect(m.find("POST", "/auth/social/google")).toHaveLength(0);
  });

  it("rejects an old sign-in attempt", async () => {
    const m = mockApi({});
    sessionStorage.setItem("cr_social_flow", JSON.stringify({ provider: "google", state: "s", verifier: "v".repeat(50), nonce: "n", next: null, createdAt: Date.now() - 11 * 60 * 1000 }));
    renderApp("/auth/callback/google?code=abc&state=s");
    expect(await screen.findByRole("alert")).toHaveTextContent(/invalid or has expired/i);
    expect(m.find("POST", "/auth/social/google")).toHaveLength(0);
  });

  it("refuses an unknown provider", async () => {
    mockApi({});
    renderApp("/auth/callback/facebook?code=abc&state=s");
    expect(await screen.findByRole("alert")).toHaveTextContent(/not supported/i);
  });

  it("does not show the test provider page when the provider runs for real", async () => {
    mockApi({ "GET /config": configWith({ oauth_google: "real" }, ["google"]) });
    renderApp("/fake-provider/oauth/google?state=s");
    expect(await screen.findByText(/only while google runs in test mode/i)).toBeInTheDocument();
    expect(screen.queryByLabelText(/^email$/i)).not.toBeInTheDocument();
  });
});
