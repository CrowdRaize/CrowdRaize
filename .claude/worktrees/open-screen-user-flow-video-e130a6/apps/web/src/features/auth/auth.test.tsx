import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useAuthStore } from "@/stores/auth";
import { err, me, mockApi, renderApp, resetApp, tokens } from "@/test/utils";

const STRONG = "Correct-Horse-Battery-9";

beforeEach(() => {
  vi.unstubAllGlobals();
  resetApp();
});

describe("sign in", () => {
  it("signs in, keeps the token in memory only and lands on /app", async () => {
    const m = mockApi({ "POST /auth/login": { body: tokens(me()) } });
    const user = userEvent.setup();
    const { router } = renderApp("/login");
    await user.type(await screen.findByLabelText(/work email/i), "elena@ledgermesh.ai");
    await user.type(screen.getByLabelText(/^password$/i), "a-long-password-1");
    await user.click(screen.getByRole("button", { name: /sign in to workspace/i }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/app"));
    expect(useAuthStore.getState().accessToken).toBe("access-1");
    expect(m.find("POST", "/auth/login")[0].body).toEqual({ email: "elena@ledgermesh.ai", password: "a-long-password-1" });
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("access-1");
  });

  it("sends a user who still has to choose a role to /choose-role", async () => {
    mockApi({ "POST /auth/login": { body: tokens(me({ role: "unassigned", status: "pending_onboarding", next_step: "choose_role" })) } });
    const user = userEvent.setup();
    const { router } = renderApp("/login");
    await user.type(await screen.findByLabelText(/work email/i), "a@b.co");
    await user.type(screen.getByLabelText(/^password$/i), "whatever-123456");
    await user.click(screen.getByRole("button", { name: /sign in to workspace/i }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/choose-role"));
  });

  it("explains wrong credentials without saying which field was wrong", async () => {
    mockApi({ "POST /auth/login": err(401, "invalid_credentials", "Email or password is incorrect.") });
    const user = userEvent.setup();
    renderApp("/login");
    await user.type(await screen.findByLabelText(/work email/i), "a@b.co");
    await user.type(screen.getByLabelText(/^password$/i), "wrong-password-1");
    await user.click(screen.getByRole("button", { name: /sign in to workspace/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is incorrect.");
  });

  it("offers to resend when the email is unverified", async () => {
    mockApi({ "POST /auth/login": err(403, "email_unverified", "Verify your email address to sign in.", { resend_url: "/api/v1/auth/verify-email/resend" }) });
    const user = userEvent.setup();
    renderApp("/login");
    await user.type(await screen.findByLabelText(/work email/i), "a@b.co");
    await user.type(screen.getByLabelText(/^password$/i), "wrong-password-1");
    await user.click(screen.getByRole("button", { name: /sign in to workspace/i }));
    expect(await screen.findByRole("link", { name: /resend verification email/i })).toHaveAttribute("href", expect.stringContaining("/verify-email?email=a%40b.co"));
  });

  it("shows the restricted-account banner with the support address from /config", async () => {
    mockApi({
      "POST /auth/login": err(403, "account_suspended", "This account is suspended. Contact support."),
      "GET /config": { body: { support_email: "support@crowdraise.test" } },
    });
    const user = userEvent.setup();
    renderApp("/login");
    await user.type(await screen.findByLabelText(/work email/i), "a@b.co");
    await user.type(screen.getByLabelText(/^password$/i), "wrong-password-1");
    await user.click(screen.getByRole("button", { name: /sign in to workspace/i }));
    expect(await screen.findByText(/restricted account/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "support@crowdraise.test" })).toHaveAttribute("href", "mailto:support@crowdraise.test");
  });

  it("hands an admin with 2FA to the MFA gate, then signs in with the code", async () => {
    const admin = me({ role: "admin" });
    const m = mockApi({
      "POST /auth/login": { body: { mfa_required: true, mfa_token: "mfa-tok", expires_in: 300 } },
      "POST /auth/login/mfa": { body: tokens(admin) },
    });
    const user = userEvent.setup();
    const { router } = renderApp("/admin/login");
    await user.type(await screen.findByLabelText(/work email/i), "admin@crowdraise.test");
    await user.type(screen.getByLabelText(/^password$/i), "admin-password-123");
    await user.click(screen.getByRole("button", { name: /continue to verification/i }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/admin/mfa"));
    await user.type(await screen.findByLabelText(/6-digit authenticator code/i), "719402");
    await user.click(screen.getByRole("button", { name: /verify 6-digit code/i }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/app"));
    expect(m.find("POST", "/auth/login/mfa")[0].body).toEqual({ mfa_token: "mfa-tok", code: "719402" });
  });

  it("sends the MFA gate back to admin sign-in when there is no challenge", async () => {
    mockApi({});
    const { router } = renderApp("/admin/mfa");
    await waitFor(() => expect(router.state.location.pathname).toBe("/admin/login"));
  });

  it("treats a rate-limited refresh as slow down, not as signed out", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let calls = 0;
      mockApi({ "POST /auth/token/refresh": () => (++calls === 1 ? err(429, "rate_limited", "Too many requests.") : { body: tokens(me()) }) });
      const { router } = renderApp("/app");
      await vi.advanceTimersByTimeAsync(1500);
      await waitFor(() => expect(calls).toBe(2));
      expect(router.state.location.pathname).toBe("/app");
    } finally {
      vi.useRealTimers();
    }
  });

  it("restores a session from the refresh cookie and skips the login screen", async () => {
    mockApi({ "POST /auth/token/refresh": { body: tokens(me()) } });
    const { router } = renderApp("/login");
    await waitFor(() => expect(router.state.location.pathname).toBe("/app"));
    expect(await screen.findByRole("heading", { name: /fundraising command center/i })).toBeInTheDocument();
  });
});

describe("sign up", () => {
  it("does not offer an Admin role and sends no role to the backend", async () => {
    const m = mockApi({ "POST /auth/register": { status: 202, body: { message: "Check your email to finish creating your account." } } });
    const user = userEvent.setup();
    const { router } = renderApp("/register");
    expect(screen.queryByText(/admin/i)).toBeNull();
    await user.type(await screen.findByLabelText(/full legal name/i), "Elena Rostova");
    await user.type(screen.getByLabelText(/work email/i), "elena@company.com");
    await user.type(screen.getByLabelText(/^password$/i), STRONG);
    await user.type(screen.getByLabelText(/confirm password/i), STRONG);
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: /create crowdraise account/i }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/verify-email"));
    expect(m.find("POST", "/auth/register")[0].body).toEqual({ full_name: "Elena Rostova", email: "elena@company.com", password: STRONG });
    expect(router.state.location.search).toContain("email=elena%40company.com");
  });

  it("blocks submit for short passwords, mismatches and unchecked terms", async () => {
    const m = mockApi({});
    const user = userEvent.setup();
    renderApp("/register");
    await user.type(await screen.findByLabelText(/full legal name/i), "Elena Rostova");
    await user.type(screen.getByLabelText(/work email/i), "elena@company.com");
    await user.type(screen.getByLabelText(/^password$/i), "short");
    await user.type(screen.getByLabelText(/confirm password/i), "different");
    await user.click(screen.getByRole("button", { name: /create crowdraise account/i }));
    expect(await screen.findByText(/use 12 to 128 characters/i)).toBeInTheDocument();
    expect(screen.getByText(/passwords do not match/i)).toBeInTheDocument();
    expect(screen.getByText(/must accept the terms of service/i)).toBeInTheDocument();
    expect(m.find("POST", "/auth/register")).toHaveLength(0);
  });

  it("shows the server's weak-password reason on the password field", async () => {
    mockApi({ "POST /auth/register": err(400, "weak_password", "This password is too common.", { fields: { password: ["This password is too common."] } }) });
    const user = userEvent.setup();
    renderApp("/register");
    await user.type(await screen.findByLabelText(/full legal name/i), "Elena Rostova");
    await user.type(screen.getByLabelText(/work email/i), "elena@company.com");
    await user.type(screen.getByLabelText(/^password$/i), "password1234");
    await user.type(screen.getByLabelText(/confirm password/i), "password1234");
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByRole("button", { name: /create crowdraise account/i }));
    expect(await screen.findByText("This password is too common.")).toBeInTheDocument();
  });
});

describe("verify email", () => {
  it("verifies the emailed token exactly once and offers sign in", async () => {
    const m = mockApi({ "POST /auth/verify-email": { body: { user: { id: "u1", email: "a@b.co", full_name: "A B", role: "unassigned", status: "pending_onboarding" } } } });
    renderApp("/verify-email?token=tok-once");
    expect(await screen.findByRole("heading", { name: /email verified/i })).toBeInTheDocument();
    expect(m.find("POST", "/auth/verify-email")).toHaveLength(1);
    expect(m.find("POST", "/auth/verify-email")[0].body).toEqual({ token: "tok-once" });
    expect(screen.getByRole("link", { name: /continue to sign in/i })).toHaveAttribute("href", "/login");
  });

  it("explains an expired link and lets the user ask for a new one", async () => {
    const m = mockApi({
      "POST /auth/verify-email": err(400, "token_invalid", "This link is invalid or has expired.", { resend_url: "/api/v1/auth/verify-email/resend" }),
      "POST /auth/verify-email/resend": { status: 202, body: { message: "If an account needs verifying, we've sent a new link." } },
    });
    const user = userEvent.setup();
    renderApp("/verify-email?token=tok-old&email=a%40b.co");
    expect(await screen.findByText(/invalid, already used, or has expired/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /resend verification email/i }));
    expect(await screen.findByText(/we've sent a new link/i)).toBeInTheDocument();
    expect(m.find("POST", "/auth/verify-email/resend")[0].body).toEqual({ email: "a@b.co" });
  });

  it("after sign up shows the inbox state with a resend cooldown", async () => {
    mockApi({});
    renderApp("/verify-email?email=elena%40company.com&sent=1");
    expect(await screen.findByRole("heading", { name: /check your inbox/i })).toBeInTheDocument();
    expect(screen.getByText("elena@company.com")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /resend available in \d+s/i })).toBeDisabled();
  });
});

describe("password reset", () => {
  it("forgot password shows the server's neutral message", async () => {
    const m = mockApi({ "POST /auth/password/reset": { status: 202, body: { message: "If an account exists for this email, we've sent a reset link." } } });
    const user = userEvent.setup();
    renderApp("/forgot-password");
    await user.type(await screen.findByLabelText(/work email/i), "elena@company.com");
    await user.click(screen.getByRole("button", { name: /send reset instructions/i }));
    expect(await screen.findByText(/if an account exists for this email/i)).toBeInTheDocument();
    expect(m.find("POST", "/auth/password/reset")[0].body).toEqual({ email: "elena@company.com" });
  });

  it("reset sets a new password with the emailed token", async () => {
    const m = mockApi({ "POST /auth/password/reset/confirm": { body: { message: "Your password was changed. Sign in with your new password." } } });
    const user = userEvent.setup();
    renderApp("/reset-password?token=reset-tok");
    await user.type(await screen.findByLabelText(/^new password$/i), STRONG);
    await user.type(screen.getByLabelText(/confirm new password/i), STRONG);
    await user.click(screen.getByRole("button", { name: /save new password/i }));
    expect(await screen.findByRole("heading", { name: /password changed/i })).toBeInTheDocument();
    expect(m.find("POST", "/auth/password/reset/confirm")[0].body).toEqual({ token: "reset-tok", new_password: STRONG });
  });

  it("reset with a used or expired token sends the user to request a new link", async () => {
    mockApi({ "POST /auth/password/reset/confirm": err(400, "token_invalid", "This link is invalid or has expired.") });
    const user = userEvent.setup();
    renderApp("/reset-password?token=bad");
    await user.type(await screen.findByLabelText(/^new password$/i), STRONG);
    await user.type(screen.getByLabelText(/confirm new password/i), STRONG);
    await user.click(screen.getByRole("button", { name: /save new password/i }));
    expect(await screen.findByRole("link", { name: /request a new reset link/i })).toHaveAttribute("href", "/forgot-password");
  });

  it("reset without a token shows the invalid-link state", async () => {
    mockApi({});
    renderApp("/reset-password");
    expect(await screen.findByRole("link", { name: /request a new reset link/i })).toBeInTheDocument();
  });
});

describe("role selection", () => {
  it("offers Founder, Investor and Engineer only, posts the choice and follows next_step", async () => {
    let chosen = false;
    const m = mockApi({
      "POST /auth/token/refresh": { body: tokens(me({ role: "unassigned", status: "pending_onboarding", next_step: "choose_role" })) },
      "POST /onboarding/role": () => ((chosen = true), { body: { state: "ok" } }),
      "GET /auth/me": () => ({ body: me({ role: "investor", status: "pending_onboarding", next_step: chosen ? "profile" : "choose_role" }) }),
    });
    const user = userEvent.setup();
    const { router } = renderApp("/choose-role");
    expect(await screen.findAllByRole("radio")).toHaveLength(3);
    expect(screen.queryByRole("radio", { name: /admin/i })).toBeNull();
    await user.click(screen.getByRole("radio", { name: /^investor/i }));
    await user.click(screen.getByRole("button", { name: /continue as investor/i }));
    await waitFor(() => expect(m.find("POST", "/onboarding/role")[0]?.body).toEqual({ role: "investor" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/app"));
  });

  it("needs a session", async () => {
    mockApi({});
    const { router } = renderApp("/choose-role");
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(router.state.location.search).toContain("next=%2Fchoose-role");
  });
});
