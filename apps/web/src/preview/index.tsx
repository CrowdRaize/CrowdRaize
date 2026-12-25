import { StrictMode, useState } from "react";
import { createRoot } from "react-dom/client";
import AppShell from "./plat/AppShell";
import NotificationBell from "./plat/NotificationBell";
import Notifications from "./plat/Notifications";
import NotificationPreferences from "./plat/NotificationPreferences";
import ErrorPages from "./plat/ErrorPages";
import {
  screenLinks,
  type PreviewProps,
  type Role,
  type PreviewState,
} from "./plat/fixtures";
import { Brand, Icon } from "./plat/shared";
import { FounderDashboard, InvestorDashboard, StartupProgress, IntegrationsSettings } from "./dash/Dash";
import "./plat/styles.css";
import "./dash/dash.css";
const screens: Record<string, React.ComponentType<PreviewProps>> = {
  "app-shell": AppShell,
  "notification-bell": NotificationBell,
  notifications: Notifications,
  "notification-preferences": NotificationPreferences,
  "error-pages": ErrorPages,
};
const dashScreens: Record<string, React.ComponentType<PreviewProps>> = {
  founder: FounderDashboard,
  investor: InvestorDashboard,
  progress: StartupProgress,
  integrations: IntegrationsSettings,
};
function Gallery() {
  const [role, setRole] = useState<Role>("founder"),
    [state, setState] = useState<PreviewState>("default"),
    [width, setWidth] = useState("1280"),
    [paused, setPaused] = useState(false),
    [screen, setScreen] = useState("app-shell"),
    [unread, setUnread] = useState(4);
  const params = new URLSearchParams({
    role,
    state,
    unreadCount: String(unread),
    aiBudgetPaused: String(paused),
  });
  const source = `/preview/plat/${screen}?${params}`;
  return (
    <div className="gallery">
      <a className="skip-link" href="#gallery-main">
        Skip to content
      </a>
      <header className="gallery-header">
        <Brand />
        <span className="pill subtle">
          Development only
        </span>
      </header>
      <main id="gallery-main">
        <div className="gallery-intro">
          <div>
            <h1>
              Platform screens
            </h1>
            <p>App shell, notifications, preferences and error pages.</p>
          </div>
          <span className="collection-number">01 / PLAT</span>
        </div>
        <nav className="screen-grid" aria-label="Platform screens">
          {screenLinks.map((s, i) => (
            <a
              href={`/preview/plat/${s.slug}?${params}`}
              key={s.slug}
              className={`screen-card ${screen === s.slug ? "chosen" : ""}`}
              onClick={(e) => {
                if (!e.metaKey && !e.ctrlKey) {
                  e.preventDefault();
                  setScreen(s.slug);
                }
              }}
            >
              <span className="card-top">
                <span className="icon-tile">
                  <Icon name={s.icon} />
                </span>
                <span>0{i + 1}</span>
              </span>
              <strong>{s.name}</strong>
              <p>{s.description}</p>
              <span className="card-bottom">
                {s.id}
                <Icon name="arrow" size={15} />
              </span>
            </a>
          ))}
        </nav>
        <div className="preview-toolbar">
          <div className="toolbar-group">
            <label>
              Role
              <select
                aria-label="Role"
                value={role}
                onChange={(e) => setRole(e.target.value as Role)}
              >
                <option value="founder">Founder</option>
                <option value="investor">Investor</option>
                <option value="engineer">Engineer</option>
              </select>
            </label>
            <label>
              State
              <select
                aria-label="State"
                value={state}
                onChange={(e) => setState(e.target.value as PreviewState)}
              >
                {["default", "loading", "empty", "error", "offline"].map(
                  (s) => (
                    <option key={s}>{s}</option>
                  ),
                )}
              </select>
            </label>
            <label>
              Width
              <select
                aria-label="Width"
                value={width}
                onChange={(e) => setWidth(e.target.value)}
              >
                {["360", "768", "1280"].map((w) => (
                  <option key={w} value={w}>
                    {w} px
                  </option>
                ))}
              </select>
            </label>
            <label>
              Unread
              <input
                type="number"
                aria-label="Unread"
                min="0"
                max="999"
                value={unread}
                onChange={(e) => setUnread(Math.max(0, Number(e.target.value)))}
              />
            </label>
            <label className="checkbox-label">
              <input
                type="checkbox"
                checked={paused}
                onChange={(e) => setPaused(e.target.checked)}
              />
              AI paused
            </label>
          </div>
          <a
            href={source}
            target="_blank"
            rel="noreferrer"
            className="text-link"
          >
            Open screen <Icon name="arrow" size={16} />
          </a>
        </div>
        <div className="preview-viewport">
          <iframe
            key={source}
            title={`${screen} preview at ${width} pixels`}
            src={source}
            style={{ width: Number(width) }}
          />
        </div>
        <p className="gallery-note">
          Mock data only · Provisional tokens · No authentication or API
          requests
        </p>
      </main>
    </div>
  );
}
function App() {
  if (!import.meta.env.DEV)
    return (
      <main className="production-disabled">
        <h1>Preview unavailable</h1>
        <p>Platform previews are available in development only.</p>
      </main>
    );
  const parts = window.location.pathname.replace(/\/$/, "").split("/");
  const slug = parts[3];
  const isDash = parts[2] === "dash";
  if (!slug && !isDash) return <Gallery />;
  const Screen = isDash ? dashScreens[parts[3] ?? "founder"] : screens[slug];
  if (!Screen) return <ErrorPages />;
  const q = new URLSearchParams(window.location.search),
    r = q.get("role"),
    s = q.get("state");
  const role: Role = r === "investor" || r === "engineer" ? r : "founder";
  const state: PreviewState =
    s === "loading" || s === "empty" || s === "error" || s === "offline"
      ? s
      : "default";
  const n = Number(q.get("unreadCount") ?? 4);
  return (
    <Screen
      role={role}
      state={state}
      unreadCount={Number.isFinite(n) ? Math.max(0, n) : 4}
      aiBudgetPaused={q.get("aiBudgetPaused") === "true"}
    />
  );
}
export function mountPreview(el: HTMLElement) {
  createRoot(el).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}
