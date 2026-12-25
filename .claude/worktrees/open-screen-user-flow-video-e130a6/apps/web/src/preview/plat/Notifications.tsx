import { useState } from "react";
import { notifications, previewNow, type PreviewProps } from "./fixtures";
import { Frame, Icon, NoticeRow, SkeletonRows, StatePanel } from "./shared";
export default function Notifications({
  role = "founder",
  state = "default",
  unreadCount = 4,
  aiBudgetPaused = false,
}: PreviewProps) {
  const [rows, setRows] = useState(notifications),
    [tab, setTab] = useState<"all" | "unread">(
      new URLSearchParams(window.location.search).get("tab") === "unread"
        ? "unread"
        : "all",
    ),
    [retry, setRetry] = useState(false);
  const effectiveState = retry ? "default" : state;
  const unread = rows.filter((n) => n.unread).length;
  const visible =
    effectiveState === "empty"
      ? []
      : rows.filter((n) => tab === "all" || n.unread);
  function readAll() {
    setRows(rows.map((n) => ({ ...n, unread: false })));
  }
  return (
    <Frame
      {...{ role, aiBudgetPaused }}
      state={effectiveState}
      unreadCount={unreadCount === 4 ? unread : unreadCount}
      active="Notifications"
    >
      <div className="page-content" data-testid="plat-s02-page">
        <div className="breadcrumbs">
          Workspace <Icon name="chevron" size={12} /> Notifications
        </div>
        <div className="page-heading">
          <div>
            <h1>
              Notifications
            </h1>
            <p>The latest from your workspace, all in one place.</p>
          </div>
          <div className="heading-actions">
            <button
              className="button"
              data-testid="plat-s02-mark-all-read"
              disabled={!unread || effectiveState !== "default"}
              onClick={readAll}
            >
              <Icon name="check" size={16} />
              Mark all as read
            </button>
            <a
              className="button"
              data-testid="plat-s02-preferences"
              href="/preview/plat/notification-preferences"
            >
              <Icon name="sliders" size={16} />
              Preferences
            </a>
          </div>
        </div>
        <section
          className="surface notification-surface"
          aria-label="Your notifications"
        >
          <div className="list-toolbar">
            <div
              className="tabs"
              role="tablist"
              aria-label="Notification filter"
            >
              {(["all", "unread"] as const).map((t) => (
                <button
                  key={t}
                  id={`tab-${t}`}
                  role="tab"
                  aria-selected={tab === t}
                  aria-controls="notice-panel"
                  tabIndex={tab === t ? 0 : -1}
                  onKeyDown={(e) => {
                    if (
                      ["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)
                    ) {
                      e.preventDefault();
                      const next = tab === "all" ? "unread" : "all";
                      setTab(next);
                      document.getElementById(`tab-${next}`)?.focus();
                    }
                  }}
                  className={tab === t ? "selected" : ""}
                  onClick={() => setTab(t)}
                  data-testid={`plat-s02-tab-${t}`}
                >
                  {t === "all" ? "All" : "Unread"}
                  {t === "unread" && (
                    <span className="count-chip">
                      {effectiveState === "empty" ? 0 : unread}
                    </span>
                  )}
                </button>
              ))}
            </div>
            <span className="list-count">{visible.length} updates</span>
          </div>
          <div id="notice-panel" role="tabpanel" aria-labelledby={`tab-${tab}`}>
            {effectiveState === "loading" ? (
              <SkeletonRows />
            ) : effectiveState === "error" || effectiveState === "offline" ? (
              <StatePanel
                state={effectiveState}
                onRetry={() => setRetry(true)}
              />
            ) : !visible.length ? (
              <div className="state-panel" data-testid="plat-s02-empty">
                <span className="empty-ring">
                  <Icon name="check" size={28} />
                </span>
                <h3>
                  {tab === "all"
                    ? "You’re all caught up"
                    : "No unread notifications"}
                </h3>
                <p>
                  We’ll tell you when something needs you.
                </p>
                {tab === "unread" && (
                  <a
                    href="?tab=all&state=empty"
                    onClick={(e) => {
                      e.preventDefault();
                      setTab("all");
                    }}
                    className="text-link"
                  >
                    Show all <Icon name="arrow" size={15} />
                  </a>
                )}
              </div>
            ) : (
              [
                { label: "Past hour", rows: visible.filter((n) => Date.parse(previewNow) - Date.parse(n.at) < 3600000) },
                { label: "Earlier today", rows: visible.filter((n) => Date.parse(previewNow) - Date.parse(n.at) >= 3600000) },
              ]
                .filter((g) => g.rows.length)
                .map((g) => (
                  <div className="notice-group" key={g.label}>
                    <h3 className="group-label">{g.label}</h3>
                    {g.rows.map((n) => (
                      <NoticeRow
                        key={n.id}
                        notice={n}
                        onRead={() =>
                          setRows(
                            rows.map((row) =>
                              row.id === n.id ? { ...row, unread: false } : row,
                            ),
                          )
                        }
                      />
                    ))}
                  </div>
                ))
            )}
          </div>
          <div className="list-footer">
            <Icon name="shield" size={15} />
            <span>Only updates that need you or changed a record.</span>
          </div>
        </section>
        <p className="under-card-note">
          
          <a href="/preview/plat/notification-preferences">
            Choose how you hear from us <Icon name="arrow" size={13} />
          </a>
        </p>
      </div>
    </Frame>
  );
}
