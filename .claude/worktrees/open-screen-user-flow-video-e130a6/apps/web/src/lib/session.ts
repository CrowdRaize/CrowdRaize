import { ApiError, api, refreshOnce, sessionHooks } from "@/lib/api";
import { type Me, useAuthStore } from "@/stores/auth";

export type TokenResponse = {
  access_token: string;
  token_type: "Bearer";
  expires_in: number;
  user: Me;
  recovery_codes_left?: number;
};

/** Where to go for a given user. `next_step` comes from the backend (`/auth/me`); unknown values go to /app. */
export function routeForUser(me: Me): string {
  switch (me.next_step) {
    case "verify_email":
      return "/verify-email";
    case "choose_role":
      return "/choose-role";
    case "basics":
    case "background":
    case "startup_history":
    case "preferences":
    case "cv":
    case "identity":
    case "await_verification":
      return "/onboarding";
    default:
      return "/app";
  }
}

export function startSession(r: TokenResponse): Me {
  useAuthStore.getState().setSession(r.access_token, r.user);
  return r.user;
}

const RATE_LIMIT_BACKOFF_MS = [1000, 2000, 4000];

/**
 * Cookie refresh. False when there is no valid session; other failures (network, 5xx) throw.
 * A 429 only means "slow down": it is retried with a short backoff and never read as "signed out".
 */
async function refreshSession(): Promise<boolean> {
  for (let attempt = 0; ; attempt++) {
    try {
      const r = await api<TokenResponse>("/auth/token/refresh", { method: "POST", auth: false });
      startSession(r);
      return true;
    } catch (e) {
      if (e instanceof ApiError && (e.status === 401 || e.status === 400)) return false;
      if (e instanceof ApiError && e.status === 429 && attempt < RATE_LIMIT_BACKOFF_MS.length) {
        await new Promise((resolve) => setTimeout(resolve, RATE_LIMIT_BACKOFF_MS[attempt]));
        continue;
      }
      throw e;
    }
  }
}

sessionHooks.refresh = async () => {
  try {
    return await refreshSession();
  } catch {
    return false;
  }
};

let bootstrapping: Promise<void> | null = null;
/**
 * Restores the session from the refresh cookie on page load. One shared promise: React StrictMode runs effects twice in
 * development, and a second refresh with the same (already rotated) cookie would look like token reuse and end the
 * session.
 */
export function bootstrapSession(): Promise<void> {
  bootstrapping ??= (async () => {
    try {
      await refreshOnce();
    } finally {
      useAuthStore.getState().setBootstrapped();
    }
  })();
  return bootstrapping;
}

export async function signOut(): Promise<void> {
  try {
    await api<void>("/auth/logout", { method: "POST", auth: false });
  } catch {
    /* the cookie may already be gone; clear locally either way */
  }
  useAuthStore.getState().clear();
}

export async function reloadMe(): Promise<Me> {
  const me = await api<Me>("/auth/me");
  useAuthStore.getState().setMe(me);
  return me;
}

/** Test helper: lets a test start from a cold app. */
export function resetSessionForTests(): void {
  bootstrapping = null;
}
