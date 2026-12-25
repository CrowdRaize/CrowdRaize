import { api } from "@/lib/api";
import type { TokenResponse } from "@/lib/session";
import type { Me } from "@/stores/auth";
import type { SocialProvider, SocialResult } from "./social";

/** `POST /auth/login` answers with tokens, or (admin accounts with 2FA) with a challenge and no tokens. */
export type LoginResult = TokenResponse | { mfa_required: true; mfa_token: string; expires_in: number };

export const isMfaChallenge = (r: LoginResult): r is Extract<LoginResult, { mfa_required: true }> => "mfa_required" in r;

// Verified against apps/core/crowdraise/auth/urls.py and views.py.
export const login = (body: { email: string; password: string }) => api<LoginResult>("/auth/login", { method: "POST", body, auth: false });

export const loginMfa = (body: { mfa_token: string; code: string }) => api<TokenResponse>("/auth/login/mfa", { method: "POST", body, auth: false });

/** No `role`: the backend creates the account as `unassigned`; the role is chosen after email verification. */
export const register = (body: { email: string; password: string; full_name: string }) =>
  api<{ message: string }>("/auth/register", { method: "POST", body, auth: false });

export const verifyEmail = (token: string) =>
  api<{ user: Pick<Me, "id" | "email" | "full_name" | "role" | "status"> }>("/auth/verify-email", { method: "POST", body: { token }, auth: false });

export const resendVerification = (email: string) =>
  api<{ message: string }>("/auth/verify-email/resend", { method: "POST", body: { email }, auth: false });

export const requestPasswordReset = (email: string) =>
  api<{ message: string }>("/auth/password/reset", { method: "POST", body: { email }, auth: false });

export const confirmPasswordReset = (body: { token: string; new_password: string }) =>
  api<{ message: string }>("/auth/password/reset/confirm", { method: "POST", body, auth: false });

/** `POST /onboarding/role`: the role-selection screen. 409 `role_already_chosen` if it was set before. */
export const chooseRole = (role: "founder" | "investor" | "engineer") => api<unknown>("/onboarding/role", { method: "POST", body: { role } });

/** Public. Only what the auth screens need. `provider_modes` says fake or real per provider (`oauth_google`). */
export type PublicConfig = { support_email: string | null; provider_modes?: Record<string, string>; features?: { social_providers?: string[] } };
export const getPublicConfig = () => api<PublicConfig>("/config", { auth: false });

/** `POST /auth/social/{provider}`: sign in, link by verified email, or `needs_role` for a first-time person. */
export const socialSignIn = (provider: SocialProvider, body: { code: string; code_verifier: string; redirect_uri: string; nonce: string }) =>
  api<SocialResult>(`/auth/social/${provider}`, { method: "POST", body, auth: false });

/** `POST /auth/social/complete-role`: creates the account (role still `unassigned`) and signs in. The token is single-use. */
export const socialCompleteRole = (body: { signup_token: string; full_name?: string }) =>
  api<TokenResponse>("/auth/social/complete-role", { method: "POST", body, auth: false });
