import { useState, type ReactNode } from "react";
import { notifications, people, previewDateLabel, type PreviewProps } from "./fixtures";
import { Frame, Icon, NoticeRow, SkeletonRows, StatePanel } from "./shared";
export default function AppShell({
  role = "founder",
  state = "default",
  unreadCount = 4,
  aiBudgetPaused = false,
  children,
}: PreviewProps & { children?: ReactNode }) {
  const [recovered, setRecovered] = useState(false);
  return (
    <Frame {...{ role, state, unreadCount, aiBudgetPaused }}>
      <div
        className="page-content shell-page"
        data-testid="plat-s01-main-content"
      >
        <div className="breadcrumbs">
          Workspace <Icon name="chevron" size={12} /> Overview
        </div>
        <div className="page-heading">
          <div>
            <h1>
              Good afternoon, {people[role].firstName}
              
            </h1>
            <p>What changed since you were last here.</p>
          </div>
          <span className="date-stamp">{previewDateLabel}</span>
        </div>
        {children ?? (
          <>
            {state === "error" && !recovered ? (
              <StatePanel state={state} onRetry={() => setRecovered(true)} />
            ) : (
              <>
                <dl className="summary-strip" aria-label="Summary">
                  {["Startups", "Deals", "Contracts"].map((c) => (
                    <div key={c}>
                      <dt>{c}</dt>
                      <dd className="num">
                        {state === "empty" ? 0 : notifications.filter((n) => n.category === c && n.unread).length}
                      </dd>
                      <small>unread</small>
                    </div>
                  ))}
                </dl>
                <section className="queue" aria-labelledby="queue-title">
                  <div className="section-heading">
                    <h2 id="queue-title">Needs you</h2>
                    <a href="/preview/plat/notifications">All notifications</a>
                  </div>
                  {state === "loading" ? (
                    <SkeletonRows />
                  ) : state === "empty" ? (
                    <div className="queue-empty">
                      <h3>Nothing needs you right now</h3>
                      <p>New pitch, deal and contract updates will appear here.</p>
                    </div>
                  ) : (
                    <div className="queue-list">
                      {notifications.slice(0, 4).map((n) => (
                        <NoticeRow key={n.id} notice={n} onRead={() => {}} />
                      ))}
                    </div>
                  )}
                </section>
              </>
            )}
          </>
        )}
      </div>
    </Frame>
  );
}
