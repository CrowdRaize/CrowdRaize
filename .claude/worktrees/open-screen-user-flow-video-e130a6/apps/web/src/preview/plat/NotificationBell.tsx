import { useRef, useState } from "react";
import { notifications, type PreviewProps } from "./fixtures";
import {
  Brand,
  Icon,
  NoticeRow,
  SkeletonRows,
  StatePanel,
  useDismiss,
} from "./shared";
export default function NotificationBell({
  role = "founder",
  state = "default",
  unreadCount = 4,
  aiBudgetPaused = false,
}: PreviewProps) {
  const [open, setOpen] = useState(true),
    [rows, setRows] = useState(notifications),
    [cleared, setCleared] = useState(false),
    [retry, setRetry] = useState(false),
    [readCount, setReadCount] = useState(0);
  const ref = useRef<HTMLDivElement>(null),
    trigger = useRef<HTMLButtonElement>(null);
  const count =
    cleared || state === "empty" ? 0 : Math.max(0, unreadCount - readCount);
  useDismiss(ref, () => setOpen(false));
  return (
    <div className="bell-preview" data-testid="plat-bell-page">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <header className="standalone-header">
        <Brand />
        <span className="preview-word">Component preview</span>
      </header>
      <main id="main" tabIndex={-1}>
        <div className="bell-stage-header">
          <h1>
            Notification bell
          </h1>
          <p>The bell opens the latest updates in a popover, over the page you are on.</p>
        </div>
        <div className="bell-demo-bar">
          <span className="live-dot" />
          <span>{role.charAt(0).toUpperCase() + role.slice(1)} workspace</span>
          {aiBudgetPaused && <span className="demo-paused">AI paused</span>}
          <div className="bell-anchor" ref={ref}>
            <button
              ref={trigger}
              className={`icon-button demo-bell ${open ? "bell-active" : ""}`}
              aria-label={`Notifications, ${count} unread`}
              aria-expanded={open}
              aria-controls="notification-popover"
              data-testid="plat-bell-trigger"
              onClick={() => setOpen(!open)}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  setOpen(false);
                  trigger.current?.focus();
                }
              }}
            >
              <Icon name="bell" size={23} />
              {count > 0 && (
                <span className="badge">{count > 99 ? "99+" : count}</span>
              )}
            </button>
            {open && (
              <section
                id="notification-popover"
                className="notification-popover"
                aria-label="Latest notifications"
                onKeyDown={(e) => {
                  if (e.key === "Escape") {
                    setOpen(false);
                    trigger.current?.focus();
                  }
                }}
              >
                <div className="popover-heading">
                  <div>
                    <strong>Notifications</strong>
                    <span className="count-chip">{count} new</span>
                  </div>
                  <button
                    className="icon-button"
                    aria-label="Close notifications"
                    onClick={() => {
                      setOpen(false);
                      trigger.current?.focus();
                    }}
                  >
                    <Icon name="close" size={16} />
                  </button>
                </div>
                <div className="popover-subhead">
                  <span>You’re up to date with what matters.</span>
                  <button
                    className="text-link"
                    disabled={cleared || state === "loading"}
                    onClick={() => {
                      setCleared(true);
                      setRows(rows.map((n) => ({ ...n, unread: false })));
                    }}
                  >
                    Mark all as read
                  </button>
                </div>
                <div className="popover-list">
                  {state === "loading" ? (
                    <SkeletonRows />
                  ) : !retry && (state === "error" || state === "offline") ? (
                    <StatePanel state={state} onRetry={() => setRetry(true)} />
                  ) : state === "empty" ? (
                    <div className="state-panel">
                      <Icon name="check" size={28} />
                      <h3>You’re all caught up</h3>
                    </div>
                  ) : (
                    rows.slice(0, 10).map((n) => (
                      <NoticeRow
                        compact
                        key={n.id}
                        notice={n}
                        onRead={() => {
                          if (n.unread) setReadCount(readCount + 1);
                          const next = rows.map((row) =>
                            row.id === n.id ? { ...row, unread: false } : row,
                          );
                          setRows(next);
                          if (!next.some((row) => row.unread)) setCleared(true);
                        }}
                      />
                    ))
                  )}
                </div>
                <a
                  className="popover-footer"
                  data-testid="plat-bell-view-all"
                  href="/preview/plat/notifications"
                >
                  View all <Icon name="arrow" size={17} />
                </a>
              </section>
            )}
          </div>
        </div>
        <div className="bell-stage-art" aria-hidden="true">
          <div className="big-ring" />
          <div className="big-ring inner" />
          <Icon name="bell" size={70} />
        </div>
        <p className="component-caption">A quieter kind of connected.</p>
      </main>
      <footer className="standalone-footer">
        CrowdRaise design preview <span>Mock data only</span>
      </footer>
    </div>
  );
}
