import type { Me } from "@/stores/auth";

/** Providers the backend knows (`auth/oauth/__init__.py`). Which of them are offered comes from `GET /config`. */
export type SocialProvider = "google" | "linkedin";
export const SOCIAL_PROVIDERS: SocialProvider[] = ["google", "linkedin"];
export const PROVIDER_LABEL: Record<SocialProvider, string> = { google: "Google", linkedin: "LinkedIn" };

export const isSocialProvider = (value: string | undefined): value is SocialProvider => SOCIAL_PROVIDERS.includes(value as SocialProvider);

/** What the callback page needs to finish a sign-in: set before leaving for the provider, read once on return. */
type AuthPage = "/login" | "/register";
type Flow = { provider: SocialProvider; state: string; verifier: string; nonce: string; next: string | null; returnTo: AuthPage; createdAt: number };

const STORAGE_KEY = "cr_social_flow";
const FLOW_TTL_MS = 10 * 60 * 1000;

/** Replaceable in tests: the only place that leaves the app. */
export const nav = { go: (url: string) => window.location.assign(url) };

const randomString = (bytes: number): string => {
  const raw = crypto.getRandomValues(new Uint8Array(bytes));
  return btoa(String.fromCharCode(...raw)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
};

/** PKCE S256 challenge for a verifier (RFC 7636). */
export async function challengeFor(verifier: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
  return btoa(String.fromCharCode(...new Uint8Array(digest))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** Must match an entry of the backend's `AUTH_OAUTH_REDIRECT_URIS` exactly. */
export const redirectUriFor = (provider: SocialProvider) => `${window.location.origin}/auth/callback/${provider}`;

const clientIdFor = (provider: SocialProvider): string => (provider === "google" ? import.meta.env.VITE_GOOGLE_CLIENT_ID : import.meta.env.VITE_LINKEDIN_CLIENT_ID) ?? "";

export const hasClientId = (provider: SocialProvider) => clientIdFor(provider).trim() !== "";

/** Where the real providers send people to sign in. Checked against each provider's discovery document. */
const AUTHORIZE: Record<SocialProvider, { url: string; scope: string }> = {
  google: { url: "https://accounts.google.com/o/oauth2/v2/auth", scope: "openid email profile" },
  linkedin: { url: "https://www.linkedin.com/oauth/v2/authorization", scope: "openid profile email" },
};

/**
 * Leaves for the provider. `mode` is the provider's mode from `GET /config`: `fake` goes to the in-app stand-in page, so
 * local development and tests need no Google or LinkedIn account. The PKCE verifier and nonce stay in sessionStorage.
 */
export async function startSocialSignIn(provider: SocialProvider, mode: "fake" | "real", next: string | null, returnTo: AuthPage): Promise<void> {
  const flow: Flow = { provider, state: randomString(24), verifier: randomString(48), nonce: randomString(16), next, returnTo, createdAt: Date.now() };
  if (mode === "fake") {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(flow));
    nav.go(`/fake-provider/oauth/${provider}?state=${encodeURIComponent(flow.state)}`);
    return;
  }
  const { url, scope } = AUTHORIZE[provider];
  const query = new URLSearchParams({
    response_type: "code",
    client_id: clientIdFor(provider),
    redirect_uri: redirectUriFor(provider),
    scope,
    state: flow.state,
    nonce: flow.nonce,
    code_challenge: await challengeFor(flow.verifier),
    code_challenge_method: "S256",
  });
  sessionStorage.setItem(STORAGE_KEY, JSON.stringify(flow));
  nav.go(`${url}?${query.toString()}`);
}

/** An auth form that becomes active again before the callback has an abandoned attempt. */
export function discardSocialFlow(): boolean {
  try {
    if (sessionStorage.getItem(STORAGE_KEY) === null) return false;
    sessionStorage.removeItem(STORAGE_KEY);
    return true;
  } catch {
    return false;
  }
}

/** Reads and removes the stored flow. Null when it is missing, too old, for another provider, or the state differs. */
export function takeFlow(provider: SocialProvider, state: string | null): Flow | null {
  const raw = sessionStorage.getItem(STORAGE_KEY);
  sessionStorage.removeItem(STORAGE_KEY);
  if (!raw || !state) return null;
  try {
    const flow = JSON.parse(raw) as Flow;
    if (flow.provider !== provider || flow.state !== state || Date.now() - flow.createdAt > FLOW_TTL_MS) return null;
    return flow;
  } catch {
    return null;
  }
}

/** The API answers a first-time person with a sign-up token instead of a session. */
export type NeedsRole = { needs_role: true; signup_token: string; email: string; full_name: string };
export type SocialResult = { access_token: string; token_type: "Bearer"; expires_in: number; user: Me } | NeedsRole;
export const needsRole = (r: SocialResult): r is NeedsRole => "needs_role" in r;
