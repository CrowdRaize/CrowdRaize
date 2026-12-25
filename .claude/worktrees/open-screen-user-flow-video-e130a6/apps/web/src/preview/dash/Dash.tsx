import { useState, type ReactNode } from "react";
import type { PreviewProps } from "../plat/fixtures";
import { Frame, Icon, SkeletonRows, StatePanel } from "../plat/shared";
import {
  activity, founderContracts, founderMetrics, founderStartups, fundingByRange, rangeLabel, type Range,
  healthLabel, investments, investorMetrics, money, portfolioHealth, progress,
  providers, timeline, usd, type Health, type Money, type ProviderState,
} from "./fixtures";

function Page({ crumbs, title, sub, children, ...p }: PreviewProps & { crumbs: string; title: string; sub: string; children: ReactNode }) {
  return (
    <div className="page-content" data-testid={`dash-${title.toLowerCase().replaceAll(" ", "-")}`}>
      <div className="breadcrumbs">Workspace <Icon name="chevron" size={12} /> {crumbs}</div>
      <div className="page-heading">
        <div><h1>{title}</h1><p>{sub}</p></div>
      </div>
      {p.state === "loading" ? <SkeletonRows /> : p.state === "error" || p.state === "offline" ? <StatePanel state={p.state} /> : children}
    </div>
  );
}
function Metric({ label, value, note, delta }: { label: string; value: Money | number | string; note?: string; delta?: string }) {
  const text = typeof value === "object" ? money(value) : String(value);
  return (
    <div className="dash-metric" title={note}>
      <dt>{label}</dt>
      <dd className="num">{text}</dd>
      {note && <small>{note}</small>}
      {delta && <small className="delta">{delta}</small>}
    </div>
  );
}
function HealthChip({ h }: { h: Health }) {
  return <span className={`health health-${h}`}>{healthLabel[h]}</span>;
}
function Bar({ pct, mark, label }: { pct: number; mark?: number; label: string }) {
  return (
    <div className="bar" role="img" aria-label={label}>
      <span style={{ width: `${pct}%` }} />
      {mark !== undefined && <i style={{ left: `${mark}%` }} />}
    </div>
  );
}
function AsstSlot() {
  return <div className="asst-slot">ASST-S01 slot, reserved for the investor assistant panel</div>;
}
function EmptyBlock({ title, body }: { title: string; body: string }) {
  return <div className="queue-empty"><h3>{title}</h3><p>{body}</p></div>;
}

export function FounderDashboard(p: PreviewProps) {
  const empty = p.state === "empty";
  const [range, setRange] = useState<Range>("90d");
  const series = fundingByRange[range];
  const max = Math.max(...series.flatMap((s) => [s.v, s.p]), 1);
  const x = (i: number) => (series.length === 1 ? 300 : (i / (series.length - 1)) * 540 + 30);
  const y = (v: number) => 160 - (v / max) * 130;
  const line = (k: "v" | "p") => series.map((d, i) => `${x(i)},${y(d[k])}`).join(" ");
  return (
    <Frame {...p} role="founder" active="Overview">
      <Page {...p} crumbs="Overview" title="Dashboard" sub="Funding, contracts and milestones across your startups">
        <dl className="dash-metrics" aria-label="Metrics">
          {founderMetrics.map((m) => <Metric key={m.id} label={m.label} value={empty ? (typeof m.value === "number" ? 0 : {}) : m.value} note={empty ? undefined : m.note} delta={empty ? undefined : m.delta} />)}
        </dl>
        <div className="dash-grid">
          <section className="surface dash-card" aria-labelledby="fs">
            <header>
              <h2 id="fs">Funding over time</h2>
              <div className="segmented" role="group" aria-label="Time range">
                {(Object.keys(rangeLabel) as Range[]).map((r) => (
                  <button key={r} type="button" aria-pressed={range === r} onClick={() => setRange(r)}>{r}</button>
                ))}
              </div>
            </header>
            {empty ? <EmptyBlock title="No funding yet" body="Raised amounts appear here after your first contract is funded." /> : (
              <>
                <svg viewBox="0 0 600 190" className="chart" role="img" aria-label={`Total raised over the last ${rangeLabel[range]}, reaching ${usd(series[series.length - 1]?.v ?? 0)}, compared with the previous period`}>
                  {[0, 1, 2, 3].map((i) => <line key={i} x1="30" x2="570" y1={30 + i * 43.3} y2={30 + i * 43.3} className="grid-line" />)}
                  <polyline points={line("p")} className="series previous" />
                  <polyline points={line("v")} className="series" />
                  {series.map((d, i) => <text key={d.m} x={x(i)} y="182" textAnchor="middle" className="axis">{d.m}</text>)}
                  <text x="570" y="22" textAnchor="end" className="axis">{usd(max)}</text>
                </svg>
                <p className="legend"><span className="key current" />This period <span className="key prior" />Previous period</p>
              </>
            )}
          </section>
          <section className="surface dash-card" aria-labelledby="ra">
            <h2 id="ra">Recent activity</h2>
            {empty ? <EmptyBlock title="Nothing yet" body="Contract, payment and milestone events show up here." /> : (
              <ul className="plain-list">{activity.map((a) => <li key={a.id}><span>{a.text}</span><time>{a.at}</time></li>)}</ul>
            )}
          </section>
        </div>
        <section aria-labelledby="st">
          <div className="section-heading"><h2 id="st">Your startups</h2><a href="#my-startups">All startups</a></div>
          {empty ? <EmptyBlock title="No startups yet" body="Create your first startup to start raising." /> : (
            <div className="dash-cards">
              {founderStartups.map((s) => (
                <article className="surface dash-card" key={s.id}>
                  <header><h3>{s.name}</h3><span className="chip">{s.status}</span></header>
                  <p className="muted">{s.round} round, {s.views} pitch views</p>
                  <Bar pct={Math.round((s.raised / s.target) * 100)} label={`${usd(s.raised)} of ${usd(s.target)} raised`} />
                  <p className="num">{usd(s.raised)} of {usd(s.target)}</p>
                </article>
              ))}
            </div>
          )}
        </section>
        <div className="dash-grid">
          <section className="surface dash-card" aria-labelledby="ct">
            <h2 id="ct">Contracts</h2>
            {empty ? <EmptyBlock title="No contracts yet" body="Accepted deals become contracts here." /> : (
              <table className="dash-table">
                <thead><tr><th>Investor</th><th>Current milestone</th><th>Next deadline</th></tr></thead>
                <tbody>{founderContracts.map((c) => (
                  <tr key={c.id}><td>{c.investor}<span className="chip">{c.state}</span></td><td>{c.milestone}</td><td className="num">{c.due}<small>{c.days} days left</small></td></tr>
                ))}</tbody>
              </table>
            )}
          </section>
          <section className="surface dash-card" aria-labelledby="mt">
            <h2 id="mt">Milestone timeline</h2>
            {empty ? <EmptyBlock title="No milestones" body="Milestones appear once a contract is signed." /> : (
              <ol className="timeline">{timeline.map((t) => <li key={t.id} className={`tl-${t.status.replaceAll(" ", "-").toLowerCase()}`}><strong>{t.label}</strong><span>{t.status}, {t.at}</span></li>)}</ol>
            )}
          </section>
        </div>
      </Page>
    </Frame>
  );
}

export function InvestorDashboard(p: PreviewProps) {
  const empty = p.state === "empty";
  return (
    <Frame {...p} role="investor" active="Overview">
      <Page {...p} crumbs="Overview" title="Dashboard" sub="Capital, returns and how your investments are progressing">
        <dl className="dash-metrics lead" aria-label="Metrics">
          {investorMetrics.map((m) => <Metric key={m.id} label={m.label} value={empty ? (typeof m.value === "string" ? "0.00%" : {}) : m.value} />)}
          <div className="dash-metric">
            <dt>Portfolio health</dt>
            <dd>{empty ? <HealthChip h="unknown" /> : <HealthChip h={portfolioHealth.worst} />}</dd>
            <small>{empty ? "No investments yet" : `${portfolioHealth.counts.on_track} on track, ${portfolioHealth.counts.at_risk} at risk, ${portfolioHealth.counts.unknown} unknown`}</small>
          </div>
        </dl>
        {!empty && (
          <section className="surface dash-card" aria-labelledby="sh">
            <h2 id="sh">Where your capital sits</h2>
            <div className="share" role="img" aria-label="Capital deployed: $45,000.00 held and $75,000.00 released">
              <span className="released" style={{ width: "62.5%" }} />
              <span className="held" style={{ width: "37.5%" }} />
            </div>
            <p className="share-legend">
              <span>Released <b>$75,000.00</b></span>
              <span>Held <b>$45,000.00</b></span>
              <span>Returned so far <b>$13,500.00</b></span>
            </p>
          </section>
        )}
        <section aria-labelledby="inv">
          <div className="section-heading"><h2 id="inv">Your investments</h2><a href="#my-investments">All investments</a></div>
          {empty ? <EmptyBlock title="No investments yet" body="Browse startups to make your first investment." /> : (
            <div className="dash-cards">
              {investments.map((i) => (
                <article className="surface dash-card" key={i.id}>
                  <header><h3>{i.startup}</h3><HealthChip h={i.health} /></header>
                  <dl className="split">
                    <div><dt>Deployed</dt><dd className="num">{usd(i.deployed)}</dd></div>
                    <div><dt>Held</dt><dd className="num">{usd(i.held)}</dd></div>
                    <div><dt>Released</dt><dd className="num">{usd(i.released)}</dd></div>
                    <div><dt>Returns</dt><dd className="num">{usd(i.returns)}</dd></div>
                  </dl>
                  <p className="muted">Next: {i.next}</p>
                  <p className="muted">Last: {i.last}</p>
                  <a className="text-link" href="/preview/dash/progress">View progress <Icon name="arrow" size={14} /></a>
                </article>
              ))}
            </div>
          )}
        </section>
        <AsstSlot />
      </Page>
    </Frame>
  );
}

export function StartupProgress(p: PreviewProps) {
  const j = progress.jira, empty = p.state === "empty";
  const maxV = Math.max(...j.velocity.map((v) => v.p));
  return (
    <Frame {...p} role="investor" active="My investments">
      <Page {...p} crumbs={`My investments › ${progress.startup} › Progress`} title="Startup progress" sub={`${progress.startup}, updated ${progress.fetched}`}>
        {empty ? (
          <EmptyBlock title="No progress data yet" body="The founder has not connected Jira or Notion for this startup, so the indicator is unknown." />
        ) : (
          <>
            <div className="progress-head surface dash-card">
              <div><span className="muted">Jira indicator</span><HealthChip h={progress.health} /></div>
              <p className="muted">Sprint completion is 21 points behind the share of the sprint that has passed.</p>
            </div>
            <div className="dash-grid">
              <section className="surface dash-card" aria-labelledby="sp">
                <h2 id="sp">{j.sprint}</h2>
                <p className="muted">{j.start} to {j.end}</p>
                <Bar pct={j.completion} mark={j.expected} label={`${j.completion}% complete, ${j.expected}% of the sprint has passed`} />
                <p className="num">{j.completion}% complete, {j.expected}% of the time used, {j.open} open issues</p>
              </section>
              <section className="surface dash-card" aria-labelledby="vl">
                <h2 id="vl">Velocity</h2>
                <div className="velocity" role="img" aria-label={`Points per sprint: ${j.velocity.map((v) => `${v.s} ${v.p}`).join(", ")}`}>
                  {j.velocity.map((v, i) => (
                    <div key={v.s}><span className={i === j.velocity.length - 1 ? "latest" : ""} style={{ height: `${(v.p / maxV) * 100}%` }} /><small>{v.s}</small></div>
                  ))}
                </div>
              </section>
            </div>
            <div className="dash-grid">
              <section className="surface dash-card" aria-labelledby="bl">
                <h2 id="bl">Blockers</h2>
                <ul className="plain-list">{j.blockers.map((b) => <li key={b}><span>{b}</span></li>)}</ul>
              </section>
              <section className="surface dash-card" aria-labelledby="ri">
                <h2 id="ri">Recent issues</h2>
                <ul className="plain-list">{j.issues.map((i) => <li key={i.key}><span><span className="num">{i.key}</span> {i.title}</span><span className="chip">{i.status}</span></li>)}</ul>
              </section>
            </div>
            <div className="dash-grid">
              <section className="surface dash-card" aria-labelledby="np">
                <h2 id="np">Notion pages</h2>
                <ul className="plain-list">{Object.entries(progress.notion.pages).map(([k, v]) => <li key={k}><span>{k}</span><span className="num">{v}</span></li>)}</ul>
              </section>
              <section className="surface dash-card" aria-labelledby="mn">
                <h2 id="mn">Milestone notes</h2>
                <ul className="plain-list">{progress.notion.notes.map((n) => <li key={n}><span>{n}</span></li>)}</ul>
              </section>
            </div>
          </>
        )}
        <AsstSlot />
      </Page>
    </Frame>
  );
}

export function IntegrationsSettings(p: PreviewProps) {
  const [st, setSt] = useState<Record<string, ProviderState>>({ jira: "connected", notion: p.state === "empty" ? "not_connected" : "error" });
  const [sel, setSel] = useState<Record<string, string[]>>({ jira: ["Loom Labs board"], notion: [] });
  const set = (id: string, s: ProviderState) => setSt({ ...st, [id]: s });
  return (
    <Frame {...p} role="founder" active="My startups">
      <Page {...p} crumbs="My startups › Loom Labs › Integrations" title="Integrations" sub="Connect Jira and Notion so investors can follow progress. Access is read-only.">
        <div className="dash-cards">
          {providers.map((pr) => {
            const s = st[pr.id] ?? "not_connected";
            return (
              <article className="surface dash-card" key={pr.id} data-testid={`dash-s04-${pr.id}`}>
                <header><h3>{pr.name}</h3><span className={`chip state-${s}`}>{{ not_connected: "Not connected", connecting: "Connecting", connected: "Connected", error: "Needs attention" }[s]}</span></header>
                <p className="muted">{pr.blurb}</p>
                {s === "error" && <p className="inline-error" role="alert">The connection was revoked in {pr.name}. Reconnect to resume syncing.</p>}
                {s === "connected" && (
                  <fieldset>
                    <legend>Projects for Loom Labs</legend>
                    {pr.resources.map((r) => (
                      <label key={r} className="check">
                        <input type="checkbox" checked={(sel[pr.id] ?? []).includes(r)} onChange={(e) => setSel({ ...sel, [pr.id]: e.target.checked ? [...(sel[pr.id] ?? []), r] : (sel[pr.id] ?? []).filter((x) => x !== r) })} />
                        {r}
                      </label>
                    ))}
                    <p className="muted">Last synced 4 minutes ago</p>
                  </fieldset>
                )}
                <div className="card-actions">
                  {(s === "not_connected" || s === "error") && <button className="button primary" onClick={() => set(pr.id, "connecting")}>{s === "error" ? "Reconnect" : "Connect"} {pr.name}</button>}
                  {s === "connecting" && <button className="button" onClick={() => set(pr.id, "connected")}>Finish in {pr.name}…</button>}
                  {s === "connected" && <><button className="button">Sync now</button><button className="button" onClick={() => set(pr.id, "not_connected")}>Disconnect</button></>}
                </div>
              </article>
            );
          })}
        </div>
      </Page>
    </Frame>
  );
}
