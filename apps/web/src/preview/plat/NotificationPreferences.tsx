import { useState } from "react";
import { categories, preferenceRows, type PreviewProps } from "./fixtures";
import { Frame, Icon, StatePanel } from "./shared";
export default function NotificationPreferences({
  role = "founder",
  state = "default",
  unreadCount = 4,
  aiBudgetPaused = false,
}: PreviewProps) {
  const [values, setValues] = useState<Record<string, boolean>>({}),
    [saved, setSaved] = useState(false),
    [retry, setRetry] = useState(false);
  const initialTab = new URLSearchParams(window.location.search).get(
    "settings",
  );
  const [settingsTab, setSettingsTab] = useState(
    initialTab === "profile"
      ? "Profile"
      : initialTab === "security"
        ? "Security"
        : "Notifications",
  );
  return (
    <Frame {...{ role, state, unreadCount, aiBudgetPaused }} active="Settings">
      <div
        className="page-content preferences-page"
        data-testid="plat-s03-page"
      >
        <div className="breadcrumbs">
          Workspace <Icon name="chevron" size={12} /> Settings{" "}
          <Icon name="chevron" size={12} /> {settingsTab}
        </div>
        <div className="page-heading">
          <div>
            <h1>
              Settings
            </h1>
            <p>Your profile, security and notification settings</p>
          </div>
        </div>
        <div className="settings-tabs" role="tablist" aria-label="Settings">
          {["Profile", "Security", "Notifications"].map((label, i) => (
            <button
              role="tab"
              id={`settings-${i}`}
              aria-controls="settings-panel"
              aria-selected={settingsTab === label}
              tabIndex={settingsTab === label ? 0 : -1}
              onKeyDown={(e) => {
                if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
                  e.preventDefault();
                  const next = (i + (e.key === "ArrowRight" ? 1 : 2)) % 3;
                  setSettingsTab(
                    ["Profile", "Security", "Notifications"][next],
                  );
                  document.getElementById(`settings-${next}`)?.focus();
                }
              }}
              key={label}
              className={settingsTab === label ? "selected" : ""}
              onClick={() => setSettingsTab(label)}
            >
              <Icon
                name={i === 0 ? "user" : i === 1 ? "shield" : "bell"}
                size={17}
              />
              {label}
            </button>
          ))}
        </div>
        <section
          id="settings-panel"
          role="tabpanel"
          aria-labelledby={`settings-${["Profile", "Security", "Notifications"].indexOf(settingsTab)}`}
          className="surface preference-surface"
        >
          {settingsTab !== "Notifications" ? (
            <div className="state-panel">
              <span className="icon-tile">
                <Icon name={settingsTab === "Profile" ? "user" : "shield"} />
              </span>
              <h3>{settingsTab}</h3>
              <p>This settings screen is outside the PLAT preview.</p>
              <button
                className="button"
                onClick={() => setSettingsTab("Notifications")}
              >
                Notification preferences <Icon name="arrow" size={16} />
              </button>
            </div>
          ) : (
            <>
              <div className="preferences-heading">
                <span className="icon-tile">
                  <Icon name="bell" />
                </span>
                <div>
                  <h2>Notification preferences</h2>
                  <p>Choose what reaches you, and where.</p>
                </div>
                <span className="pill subtle">
                  <Icon name="sliders" size={13} /> PERSONAL PREFERENCES
                </span>
              </div>
              <div className="info-banner">
                <Icon name="lock" size={17} />
                <p>
                  Some updates are essential. Security and financial
                  notifications stay on to keep your account protected.
                </p>
              </div>
              {!retry && (state === "error" || state === "offline") ? (
                <StatePanel state={state} onRetry={() => setRetry(true)} />
              ) : state === "empty" ? (
                <div className="state-panel">
                  <h3>No preferences available</h3>
                  <p>Your notification preferences will appear here.</p>
                </div>
              ) : (
                <div className="table-scroll" aria-busy={state === "loading"}>
                  <table className="preferences-table">
                    <caption className="sr-only">
                      Notification channels grouped by category
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Notification type</th>
                        <th scope="col">In-app</th>
                        <th scope="col">Email</th>
                        <th scope="col">Push</th>
                      </tr>
                    </thead>
                    {categories.map((category, index) => (
                      <tbody key={category}>
                        <tr className="category-heading">
                          <th colSpan={4} scope="rowgroup">
                            {category}
                          </th>
                        </tr>
                        {preferenceRows
                          .filter((row) => row.category === index)
                          .map((row) => (
                            <tr key={row.id}>
                              <th scope="row">
                                <span className="preference-title">
                                  {row.title}
                                  {row.mandatory && (
                                    <span
                                      className="lock-tooltip"
                                      tabIndex={0}
                                      title="Required for security or financial updates"
                                      aria-label="Required for security or financial updates"
                                    >
                                      <Icon name="lock" size={13} />
                                      <span role="tooltip">
                                        Required for security or financial
                                        updates
                                      </span>
                                    </span>
                                  )}
                                </span>
                                <span className="preference-description">
                                  {row.description}
                                </span>
                              </th>
                              {row.channels.map((available, channel) => (
                                <td key={channel}>
                                  {!available ? (
                                    <span
                                      className="unavailable"
                                      aria-label="Channel unavailable"
                                    >
                                      —
                                    </span>
                                  ) : (
                                    <button
                                      role="switch"
                                      type="button"
                                      aria-label={`${row.title}: ${["In-app", "Email", "Push"][channel]}`}
                                      aria-checked={
                                        row.mandatory ||
                                        (values[`${row.id}-${channel}`] ??
                                          channel !== 2)
                                      }
                                      aria-describedby={
                                        row.mandatory
                                          ? "required-note"
                                          : undefined
                                      }
                                      disabled={
                                        row.mandatory || state === "loading"
                                      }
                                      title={
                                        row.mandatory
                                          ? "Required for security or financial updates"
                                          : undefined
                                      }
                                      className={`switch ${row.mandatory || (values[`${row.id}-${channel}`] ?? channel !== 2) ? "on" : ""}`}
                                      data-testid={`plat-s03-${row.id}-${channel}`}
                                      onClick={() => {
                                        setSaved(false);
                                        setValues({
                                          ...values,
                                          [`${row.id}-${channel}`]: !(
                                            values[`${row.id}-${channel}`] ??
                                            channel !== 2
                                          ),
                                        });
                                      }}
                                    >
                                      <span />
                                    </button>
                                  )}
                                </td>
                              ))}
                            </tr>
                          ))}
                      </tbody>
                    ))}
                  </table>
                </div>
              )}
              <div className="preferences-footer">
                <span id="required-note">
                  <Icon name="lock" size={14} />
                  Required for security or financial updates
                </span>
                <button
                  className="button primary"
                  data-testid="plat-s03-save"
                  disabled={
                    state === "loading" ||
                    (!retry && (state === "error" || state === "offline"))
                  }
                  onClick={() => setSaved(true)}
                >
                  {saved ? (
                    <>
                      <Icon name="check" size={16} />
                      Preferences saved
                    </>
                  ) : (
                    <>
                      Save preferences <Icon name="arrow" size={16} />
                    </>
                  )}
                </button>
              </div>
              <span className="sr-only" role="status">
                {saved ? "Preferences saved in this preview." : ""}
              </span>
            </>
          )}
        </section>
        <p className="under-card-note">
          Preferences apply to this mock preview only.
        </p>
      </div>
    </Frame>
  );
}
