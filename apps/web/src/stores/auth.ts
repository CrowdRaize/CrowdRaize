import { create } from "zustand";

export type Role = "founder" | "investor" | "engineer" | "admin" | "unassigned";
export type UserStatus =
  | "pending_email"
  | "pending_onboarding"
  | "pending_verification"
  | "active"
  | "rejected"
  | "suspended"
  | "deactivated";

/** `GET /auth/me`. Admins also receive an `admin` block, which this module does not use yet. */
export type Me = {
  id: string;
  email: string;
  full_name: string;
  role: Role;
  status: UserStatus;
  country: string | null;
  email_verified_at: string | null;
  next_step: string | null;
  has_password: boolean;
  admin?: { is_super_admin: boolean; permissions: string[]; mfa_enrolled?: boolean };
};

export type MfaChallenge = { mfaToken: string; email: string; expiresAt: number };

type AuthState = {
  /** Memory only. Never written to storage (backend contract). */
  accessToken: string | null;
  me: Me | null;
  bootstrapped: boolean;
  /** Held between the password step and the code step of an admin sign-in. */
  mfa: MfaChallenge | null;
  setSession: (accessToken: string, me: Me) => void;
  setMe: (me: Me) => void;
  setAccessToken: (accessToken: string) => void;
  setBootstrapped: () => void;
  setMfa: (mfa: MfaChallenge | null) => void;
  clear: () => void;
};

export const useAuthStore = create<AuthState>((set) => ({
  accessToken: null,
  me: null,
  bootstrapped: false,
  mfa: null,
  setSession: (accessToken, me) => set({ accessToken, me, mfa: null }),
  setMe: (me) => set({ me }),
  setAccessToken: (accessToken) => set({ accessToken }),
  setBootstrapped: () => set({ bootstrapped: true }),
  setMfa: (mfa) => set({ mfa }),
  clear: () => set({ accessToken: null, me: null, mfa: null }),
}));
