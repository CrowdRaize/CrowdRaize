import { useQuery } from "@tanstack/react-query";
import { type ReactElement, useEffect, useState } from "react";
import { useLocation } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { authMessage } from "../errors";
import { getPublicConfig } from "../api";
import { PROVIDER_LABEL, SOCIAL_PROVIDERS, type SocialProvider, discardSocialFlow, hasClientId, startSocialSignIn } from "../social";

const GoogleMark = () => (
  <svg viewBox="0 0 24 24" className="h-5 w-5" aria-hidden="true">
    <path fill="#4285F4" d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.5h6.5a5.6 5.6 0 0 1-2.4 3.7v3h3.9c2.3-2.1 3.5-5.2 3.5-8.9z" />
    <path fill="#34A853" d="M12 24c3.2 0 6-1.1 7.9-3l-3.9-3c-1.1.7-2.4 1.2-4 1.2-3.1 0-5.7-2.1-6.6-4.9H1.4v3.1A12 12 0 0 0 12 24z" />
    <path fill="#FBBC05" d="M5.4 14.3a7.2 7.2 0 0 1 0-4.6V6.6H1.4a12 12 0 0 0 0 10.8l4-3.1z" />
    <path fill="#EA4335" d="M12 4.8c1.8 0 3.3.6 4.5 1.8l3.4-3.4A12 12 0 0 0 1.4 6.6l4 3.1C6.3 6.9 8.9 4.8 12 4.8z" />
  </svg>
);

const LinkedInMark = () => (
  <svg viewBox="0 0 24 24" className="h-5 w-5" aria-hidden="true">
    <rect width="24" height="24" rx="4" fill="#0A66C2" />
    <path fill="#fff" d="M7.1 9.5H4.6V19h2.5V9.5zM5.9 5.2a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3zM19.4 13.6c0-2.6-1.4-4.3-3.6-4.3-1.2 0-2 .6-2.4 1.2V9.5H11V19h2.5v-5.1c0-1.3.6-2.1 1.7-2.1 1 0 1.5.7 1.5 2.1V19h2.7v-5.4z" />
  </svg>
);

const MARKS: Record<SocialProvider, () => ReactElement> = { google: GoogleMark, linkedin: LinkedInMark };

/**
 * "Continue with Google / LinkedIn", for `/login` and `/register`. Offers only what `GET /config` lists, and a real
 * provider only when its client id is set for this build. Renders nothing when no provider is available.
 */
export function SocialButtons({ next = null }: { next?: string | null }) {
  const { data: config } = useQuery({ queryKey: ["public-config"], queryFn: getPublicConfig, staleTime: 5 * 60 * 1000 });
  const { pathname, state } = useLocation();
  const [busy, setBusy] = useState<SocialProvider | null>(null);
  const [error, setError] = useState<string | null>(() => typeof state?.socialAuthError === "string" ? state.socialAuthError : null);

  useEffect(() => {
    const resetAbandonedAttempt = () => {
      if (!discardSocialFlow()) return;
      setBusy(null);
      setError("Social sign-in was interrupted. Try again or continue with your email.");
    };
    const onVisible = () => {
      if (document.visibilityState === "visible") resetAbandonedAttempt();
    };
    const onPageShow = (event: PageTransitionEvent) => {
      if (event.persisted) resetAbandonedAttempt();
    };
    resetAbandonedAttempt();
    window.addEventListener("pageshow", onPageShow);
    window.addEventListener("focus", resetAbandonedAttempt);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.removeEventListener("pageshow", onPageShow);
      window.removeEventListener("focus", resetAbandonedAttempt);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);

  const offered = SOCIAL_PROVIDERS.filter((p) => {
    if (!config?.features?.social_providers?.includes(p)) return false;
    return config.provider_modes?.[`oauth_${p}`] === "fake" || hasClientId(p);
  });
  if (offered.length === 0) return null;

  const go = async (provider: SocialProvider) => {
    setError(null);
    setBusy(provider);
    try {
      await startSocialSignIn(provider, config?.provider_modes?.[`oauth_${provider}`] === "fake" ? "fake" : "real", next, pathname === "/register" ? "/register" : "/login");
    } catch (e) {
      discardSocialFlow();
      setError(authMessage(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="flex flex-col gap-gutter-sm">
      {error && <Alert>{error}</Alert>}
      {offered.map((provider) => {
        const Mark = MARKS[provider];
        return (
          <Button key={provider} variant="secondary" className="font-body text-body-lg" disabled={busy !== null} loading={busy === provider} loadingLabel={`Opening ${PROVIDER_LABEL[provider]}...`} onClick={() => void go(provider)}>
            <span className="inline-flex items-center gap-gutter-sm">
              <Mark />
              Continue with {PROVIDER_LABEL[provider]}
            </span>
          </Button>
        );
      })}
      <div className="flex items-center gap-gutter-sm py-1 text-body-sm text-on-surface-muted" role="separator" aria-label="or">
        <span className="h-px flex-1 bg-outline-variant" />
        <span>or use your email</span>
        <span className="h-px flex-1 bg-outline-variant" />
      </div>
    </div>
  );
}
