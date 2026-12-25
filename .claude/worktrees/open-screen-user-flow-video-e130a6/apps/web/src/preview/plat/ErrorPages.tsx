import { useState } from "react";
import { mockRequestId, type PreviewProps } from "./fixtures";
import { Brand, Icon } from "./shared";
type Kind = "404" | "403" | "500" | "unavailable" | "offline";
const variants: Record<
  Kind,
  { title: string; body: string; icon: string; eyebrow: string }
> = {
  "404": {
    title: "We couldn't find that page.",
    body: "The link may have changed, or this page may have moved. Let’s get you back to familiar ground.",
    icon: "compass",
    eyebrow: "A SMALL DETOUR",
  },
  "403": {
    title: "Your account type can't open this page.",
    body: "This space belongs to a different account type. Your workspace is still right where you left it.",
    icon: "lock",
    eyebrow: "A DIFFERENT DOOR",
  },
  "500": {
    title: "Something went wrong.",
    body: "We hit an unexpected bump. Give the page another try, or share the request ID with support.",
    icon: "refresh",
    eyebrow: "A MOMENT TO REGROUP",
  },
  unavailable: {
    title: "CrowdRaise is temporarily unavailable. Try again shortly.",
    body: "We’ll be ready to help you move forward again soon.",
    icon: "leaf",
    eyebrow: "WE’LL BE RIGHT BACK",
  },
  offline: {
    title: "You're offline.",
    body: "Check your internet connection, then try again. Your next step will be here when you’re back.",
    icon: "wifi",
    eyebrow: "LET’S RECONNECT",
  },
};
export default function ErrorPages({
  state = "default",
  role = "founder",
  unreadCount = 4,
  aiBudgetPaused = false,
}: PreviewProps) {
  const query = new URLSearchParams(window.location.search).get("variant");
  const initial: Kind =
    state === "offline"
      ? "offline"
      : state === "error"
        ? "500"
        : query && query in variants
          ? (query as Kind)
          : "404";
  const [kind, setKind] = useState<Kind>(initial),
    [feedback, setFeedback] = useState("");
  const v = variants[kind];
  return (
    <div
      className="error-preview"
      data-testid="plat-s04-page"
      data-role={role}
      data-unread-count={unreadCount}
      data-ai-paused={aiBudgetPaused}
    >
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <header className="standalone-header">
        <Brand />
        <a className="support-link" href="mailto:support@example.invalid">
          Need a hand? <Icon name="arrow" size={14} />
        </a>
      </header>
      <nav className="error-variants" aria-label="Error preview variants">
        {(Object.keys(variants) as Kind[]).map((k) => (
          <button
            key={k}
            aria-pressed={kind === k}
            className={kind === k ? "selected" : ""}
            data-testid={`plat-s04-variant-${k}`}
            onClick={() => {
              setKind(k);
              setFeedback("");
            }}
          >
            {k === "unavailable"
              ? "Unavailable"
              : k === "offline"
                ? "Offline"
                : k}
          </button>
        ))}
      </nav>
      <main id="main" tabIndex={-1} className="error-main">
        <div className="error-illustration" aria-hidden="true">
          <span className="error-symbol">
            <Icon name={v.icon} size={52} />
          </span>
          <span className="illustration-code">
            {["404", "403", "500"].includes(kind) ? kind : "···"}
          </span>
        </div>
        <h1>{v.title}</h1>
        <p className="error-description">{v.body}</p>
        <div className="error-actions">
          {kind === "500" || kind === "offline" || kind === "unavailable" ? (
            <button
              className="button primary"
              data-testid="plat-s04-retry"
              onClick={() => {
                setFeedback(
                  "Preview retry complete. This is a simulated state; no network request was made.",
                );
              }}
            >
              <Icon name="refresh" size={17} />
              {kind === "500" ? "Reload" : "Retry"}
            </button>
          ) : (
            <a href="/preview/plat/app-shell" className="button primary">
              Back to workspace <Icon name="arrow" size={17} />
            </a>
          )}
          {kind !== "404" && (
            <a href="/preview/plat/app-shell" className="text-link">
              Back to workspace <Icon name="arrow" size={15} />
            </a>
          )}
        </div>
        {kind === "500" && (
          <div className="request-id" data-testid="plat-s04-request-id">
            REQUEST ID <code>{mockRequestId}</code>
          </div>
        )}
        <div className="retry-feedback" role="status">
          {feedback}
        </div>
      </main>
      <footer className="standalone-footer">
        <span>© 2026 CrowdRaise</span>
        <a href="/preview/plat">
          Preview gallery <Icon name="arrow" size={13} />
        </a>
      </footer>
    </div>
  );
}
