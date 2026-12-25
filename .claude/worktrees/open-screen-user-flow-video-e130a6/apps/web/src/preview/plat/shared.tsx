import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  navigation,
  pauseUntil,
  people,
  relativeTime,
  type Notice,
  type PreviewProps,
} from "./fixtures";
export function Icon({
  name = "grid",
  size = 20,
}: {
  name?: string;
  size?: number;
}) {
  const paths: Record<string, ReactNode> = {
    grid: (
      <>
        <rect x="3" y="3" width="7" height="7" rx="1.5" />
        <rect x="14" y="3" width="7" height="7" rx="1.5" />
        <rect x="3" y="14" width="7" height="7" rx="1.5" />
        <rect x="14" y="14" width="7" height="7" rx="1.5" />
      </>
    ),
    bell: (
      <>
        <path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4" />
      </>
    ),
    leaf: (
      <>
        <path d="M20 4C9 2 2 8 5 15s15 7 15-11Z M5 20l10-11M10 14h6M10 14V9" />
      </>
    ),
    menu: <path d="M4 6h16M4 12h16M4 18h16" />,
    close: <path d="m6 6 12 12M18 6 6 18" />,
    chevron: <path d="m9 5 7 7-7 7" />,
    down: <path d="m6 9 6 6 6-6" />,
    search: (
      <>
        <circle cx="11" cy="11" r="7" />
        <path d="m20 20-3.5-3.5" />
      </>
    ),
    arrow: <path d="M4 12h16m-6-6 6 6-6 6" />,
    layers: (
      <>
        <path d="m12 3 10 5-10 5L2 8l10-5ZM2 12l10 5 10-5M2 16l10 5 10-5" />
      </>
    ),
    file: (
      <>
        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8l-6-6Z M14 2v6h6M8 13h8M8 17h6" />
      </>
    ),
    chat: (
      <path d="M21 11a8 8 0 0 1-8 8H7l-5 3 2-6a8 8 0 1 1 17-5Z M8 10h8M8 14h4" />
    ),
    shield: (
      <>
        <path d="m12 2 9 4v6c0 6-9 10-9 10S3 18 3 12V6l9-4Z" />
        <path d="m8 12 3 3 5-6" />
      </>
    ),
    check: <path d="m5 12 4 4L19 6" />,
    pen: (
      <>
        <path d="m15 4 5 5-11 11-6 1 1-6L15 4ZM13 6l5 5" />
      </>
    ),
    wallet: (
      <>
        <rect x="3" y="5" width="18" height="15" rx="3" />
        <path d="M3 8V5l14-3v3M16 11h5v5h-5z" />
      </>
    ),
    chart: (
      <>
        <path d="M4 3v17h17M8 15v-4M13 15V7M18 15V4" />
      </>
    ),
    spark: (
      <>
        <path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5L12 3Z" />
      </>
    ),
    store: (
      <>
        <path d="M4 10v11h16V10M2 10l3-7h14l3 7M2 10c2 3 5 3 7 0 2 3 4 3 6 0 2 3 5 3 7 0M9 21v-7h6v7" />
      </>
    ),
    compass: (
      <>
        <circle cx="12" cy="12" r="9" />
        <path d="m16 8-2 6-6 2 2-6 6-2Z" />
      </>
    ),
    sliders: (
      <>
        <path d="M4 6h16M4 12h16M4 18h16" />
        <circle cx="8" cy="6" r="2" />
        <circle cx="16" cy="12" r="2" />
        <circle cx="10" cy="18" r="2" />
      </>
    ),
    lock: (
      <>
        <rect x="5" y="10" width="14" height="11" rx="2" />
        <path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3" />
      </>
    ),
    help: (
      <>
        <circle cx="12" cy="12" r="9" />
        <path d="M9 8a3 3 0 1 1 5 3c-2 1-2 1-2 3M12 17v1" />
      </>
    ),
    logout: <path d="M9 4H4v16h5M9 12h12m-5-5 5 5-5 5" />,
    wifi: (
      <>
        <path d="M3 8a15 15 0 0 1 18 0M6 12a10 10 0 0 1 12 0M9 16a5 5 0 0 1 6 0M12 20h.01M3 3l18 18" />
      </>
    ),
    refresh: (
      <path d="M20 7v5h-5M4 17v-5h5M5 8a8 8 0 0 1 14-2l1 6M4 12l1 6a8 8 0 0 0 14-2" />
    ),
    user: (
      <>
        <circle cx="12" cy="7" r="4" />
        <path d="M4 22v-3a8 8 0 0 1 16 0v3" />
      </>
    ),
  };
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.65"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {paths[name] ?? paths.grid}
    </svg>
  );
}
export function Brand() {
  return (
    <a
      className="brand"
      href="/preview/plat"
      aria-label="CrowdRaise preview home"
    >
      <span className="brand-mark">
        <Icon name="leaf" size={23} />
      </span>
      <span>
        CrowdRaise<span className="brand-dot">.</span>
      </span>
    </a>
  );
}
export function StatePanel({
  state,
  onRetry,
}: {
  state: string;
  onRetry?: () => void;
}) {
  return (
    <div className="state-panel" role="status">
      <span className="icon-tile">
        <Icon name={state === "offline" ? "wifi" : "refresh"} size={25} />
      </span>
      <h3>
        {state === "offline" ? "You're offline." : "Something went wrong."}
      </h3>
      <p>
        {state === "offline"
          ? "Check your connection and try again."
          : "CrowdRaise is temporarily unavailable. Try again shortly."}
      </p>
      <button className="button" onClick={onRetry}>
        Retry <Icon name="refresh" size={15} />
      </button>
    </div>
  );
}
export function SkeletonRows() {
  return (
    <div aria-label="Loading notifications" role="status">
      {Array.from({ length: 6 }, (_, i) => (
        <div
          className="notice-row skeleton-row"
          key={i}
          data-testid="plat-s02-skeleton"
        >
          <div className="skeleton skeleton-icon" />
          <div className="grow">
            <div className="skeleton skeleton-title" />
            <div className="skeleton skeleton-body" />
          </div>
          <div className="skeleton skeleton-time" />
        </div>
      ))}
    </div>
  );
}
export function NoticeRow({
  notice,
  onRead,
  compact = false,
}: {
  notice: Notice;
  onRead: () => void;
  compact?: boolean;
}) {
  return (
    <button
      className={`notice-row ${notice.unread ? "is-unread" : ""} ${compact ? "compact" : ""}`}
      onClick={onRead}
      aria-label={`${notice.title}${notice.unread ? ", unread" : ""}. ${notice.body}. Mark as read.`}
    >
      <span className={`notice-icon ${notice.icon}`}>
        <Icon name={notice.icon} />
      </span>
      <span className="notice-copy">
        <span className="notice-title">{notice.title}</span>
        <span className="notice-body">{notice.body}</span>
        {!compact && <span className="category-tag">{notice.category}</span>}
      </span>
      <span className="notice-meta">
        <time dateTime={notice.at}>{relativeTime(notice.at)}</time>
        {notice.unread && <span className="unread-dot" />}
      </span>
    </button>
  );
}
export function useDismiss(
  ref: React.RefObject<HTMLDivElement | null>,
  close: () => void,
) {
  useEffect(() => {
    function click(e: PointerEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) close();
    }
    function key(e: globalThis.KeyboardEvent) {
      if (e.key === "Escape") close();
    }
    document.addEventListener("pointerdown", click);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("pointerdown", click);
      document.removeEventListener("keydown", key);
    };
  }, [ref, close]);
}
export function Frame({
  role = "founder",
  state = "default",
  unreadCount = 4,
  aiBudgetPaused = false,
  children,
  active = "Overview",
}: PreviewProps & { children: ReactNode; active?: string }) {
  const [collapsed, setCollapsed] = useState(false),
    [drawer, setDrawer] = useState(false),
    [menu, setMenu] = useState(false),
    [message, setMessage] = useState("");
  const screenId =
    active === "Notifications"
      ? "plat-s02"
      : active === "Settings"
        ? "plat-s03"
        : "plat-s01";
  const person = people[role],
    avatarRef = useRef<HTMLDivElement>(null),
    drawerRef = useRef<HTMLElement>(null),
    menuButton = useRef<HTMLButtonElement>(null),
    drawerWasOpen = useRef(false);
  useDismiss(avatarRef, () => setMenu(false));
  useEffect(() => {
    if (!drawer) {
      if (drawerWasOpen.current) menuButton.current?.focus();
      drawerWasOpen.current = false;
      return;
    }
    drawerWasOpen.current = true;
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    drawerRef.current?.querySelector<HTMLElement>("button")?.focus();
    function key(e: globalThis.KeyboardEvent) {
      if (e.key === "Escape") setDrawer(false);
      if (e.key === "Tab") {
        const nodes =
          drawerRef.current?.querySelectorAll<HTMLElement>("a,button");
        if (!nodes?.length) return;
        const first = nodes[0],
          last = nodes[nodes.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    }
    document.addEventListener("keydown", key);
    return () => {
      document.body.style.overflow = previous;
      document.removeEventListener("keydown", key);
    };
  }, [drawer]);
  return (
    <div className={`app-frame ${collapsed ? "sidebar-collapsed" : ""}`}>
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <header className="topbar" data-testid={`${screenId}-topbar`}>
        <button
          data-testid={`${screenId}-menu`}
          ref={menuButton}
          className="icon-button mobile-menu"
          aria-label="Open navigation"
          aria-expanded={drawer}
          onClick={() => setDrawer(true)}
        >
          <Icon name="menu" />
        </button>
        <Brand />
        <form
          className="search-field"
          role="search"
          onSubmit={(e) => {
            e.preventDefault();
            setMessage("Search is outside this platform preview.");
          }}
        >
          <Icon name="search" size={16} />
          <input
            type="search"
            aria-label="Search the workspace"
            placeholder="Search startups, deals, contracts"
          />
          <kbd>⌘K</kbd>
        </form>
        <a
          className="icon-button header-bell"
          href="/preview/plat/notification-bell"
          aria-label={`Notifications, ${unreadCount} unread`}
        >
          <Icon name="bell" />
          {unreadCount > 0 && (
            <span className="badge">
              {unreadCount > 99 ? "99+" : unreadCount}
            </span>
          )}
        </a>
        <span className="header-divider" />
        <div ref={avatarRef} className="avatar-wrap">
          <button
            className="avatar-button"
            aria-label="Open account menu"
            aria-expanded={menu}
            onClick={() => setMenu(!menu)}
          >
            <span className="avatar">{person.initials}</span>
            <span className="avatar-summary">
              <strong>{person.name}</strong>
              <span className="role-chip">{role}</span>
            </span>
            <Icon name="down" size={14} />
          </button>
          {menu && (
            <div className="account-menu">
              <strong>{person.name}</strong>
              <span className="role-chip">{role}</span>
              <a href="/preview/plat/notification-preferences?settings=profile">
                <Icon name="user" size={16} />
                Profile
              </a>
              <a href="/preview/plat/notification-preferences?settings=security">
                <Icon name="shield" size={16} />
                Security
              </a>
              <button
                onClick={() => {
                  setMenu(false);
                  setMessage("You’re logged out of this mock preview.");
                }}
              >
                <Icon name="logout" size={16} />
                Log out
              </button>
            </div>
          )}
        </div>
      </header>
      {drawer && (
        <button
          className="drawer-backdrop"
          aria-label="Close navigation"
          onClick={() => setDrawer(false)}
        />
      )}
      <aside
        ref={drawerRef}
        className={`sidebar ${drawer ? "drawer-open" : ""}`}
        role={drawer ? "dialog" : undefined}
        aria-modal={drawer || undefined}
        aria-label={drawer ? "Main navigation" : undefined}
      >
        <div className="sidebar-top">
          <button
            className="icon-button collapse-button"
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            onClick={() => setCollapsed(!collapsed)}
          >
            <Icon name="menu" size={17} />
          </button>
          <button
            className="icon-button drawer-close"
            aria-label="Close navigation"
            onClick={() => setDrawer(false)}
          >
            <Icon name="close" />
          </button>
        </div>
        <div className="workspace-switch">
          <span className="workspace-mark">{person.company.split(" at ").pop()?.[0]}</span>
          <span className="workspace-name">
            <strong>{person.company.split(" at ").pop()}</strong>
            <small>{person.company.split(" at ")[0]}</small>
          </span>
        </div>
        <p className="nav-group-label">Workspace</p>
        <nav aria-label="Main" data-testid={`${screenId}-navigation`}>
          {navigation[role].map((item) => (
            <a
              key={item.label}
              className={`nav-item ${active === item.label ? "active" : ""}`}
              href={`#${item.label.toLowerCase().replaceAll(" ", "-")}`}
              aria-current={active === item.label ? "page" : undefined}
              title={collapsed ? item.label : undefined}
              onClick={() => {
                setMessage(`${item.label} is outside this platform preview.`);
                setDrawer(false);
              }}
            >
              <Icon name={item.icon} />
              <span>{item.label}</span>
              {item.label === "Deals" && <small>3</small>}
            </a>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <p className="nav-group-label">Account</p>
          <a
            className={`nav-item ${active === "Notifications" ? "active" : ""}`}
            href="/preview/plat/notifications"
          >
            <Icon name="bell" />
            <span>Notifications</span>
            <small>{Math.min(unreadCount, 99)}</small>
          </a>
          <a
            className={`nav-item ${active === "Settings" ? "active" : ""}`}
            href="/preview/plat/notification-preferences"
          >
            <Icon name="sliders" />
            <span>Settings</span>
          </a>
          <a className="nav-item" href="mailto:support@example.invalid">
            <Icon name="help" />
            <span>Help & support</span>
          </a>
          <div className="sidebar-foot">
            All systems operational
          </div>
        </div>
      </aside>
      <div className="workspace-main">
        {state === "offline" && (
          <div
            className="connection-banner"
            data-testid={`${screenId}-connection-banner`}
            role="status"
          >
            <Icon name="wifi" size={16} />
            You’re offline. Some information may be out of date.
          </div>
        )}
        {aiBudgetPaused && (
          <div
            className="budget-banner"
            data-testid={`${screenId}-ai-budget-banner`}
            role="status"
          >
            <Icon name="spark" size={16} />
            Some AI features are paused until {pauseUntil}.
          </div>
        )}
        {message && (
          <div className="preview-feedback" role="status">
            {message}
            <button
              className="icon-button"
              aria-label="Dismiss message"
              onClick={() => setMessage("")}
            >
              <Icon name="close" size={14} />
            </button>
          </div>
        )}
        <main id="main" tabIndex={-1}>
          {children}
        </main>
        <footer className="page-footer">
          <span>© 2026 CrowdRaise</span>

        </footer>
      </div>
    </div>
  );
}
