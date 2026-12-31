import { Activity, Plus, Settings } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { cn } from "@/lib/cn";
import { STATUS_LABEL as CONTRACT_STATUS, STATUS_TONE as CONTRACT_TONE } from "@/features/contracts/constants";
import type { ContractStatus } from "@/features/contracts/types";
import { formatWhen } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { dealMessage } from "@/features/deals/errors";
import { STAGE_LABEL } from "@/features/startups/constants";
import { Bar, Metric, Section, Welcome } from "../components/Parts";
import { TrendChart } from "../components/TrendChart";
import { cumulative, dollars, shortDate, usdOf } from "../format";
import { useDashboardLive, useFounderDashboard } from "../hooks";
import type { ContractCard, FounderDashboard as Data, StartupCard, TimelineMilestone } from "../types";

const DEAL_STAGES = [
  ["open", "Negotiating"],
  ["summary_pending", "Summary under review"],
  ["agreed", "Agreed"],
  ["contracting", "Contracting"],
] as const;

const MILESTONE_LABEL: Record<string, string> = { pending: "Not started", submitted: "Evidence submitted", rejected: "Revision needed", approved: "Approved", escalated: "Escalated", partially_released: "Partly released", released: "Released", refunded: "Refunded" };
const MILESTONE_TONE: Record<string, string> = { released: "bg-success-container text-on-success-container", approved: "bg-success-container text-on-success-container", rejected: "bg-warning-container text-on-warning-container", escalated: "bg-error-container text-on-error-container", submitted: "bg-primary-container text-on-primary-container" };

type Action = { key: string; tag: string; tone: string; when: string; title: string; body: string; to: string; cta: string; sort: number };

/** Everything the founder needs to act on, from data the dashboard already has: open offers, signatures, deadlines, holds. */
function actionsFor(data: Data, startupId: string): Action[] {
  const s = data.startups.find((x) => x.id === startupId);
  const out: Action[] = [];
  for (const o of s?.offers ?? []) {
    const lo = o.latest_offer;
    const offerDetail = lo
      ? `${dollars(lo.investment_amount_minor)} for ${lo.equity_pct}% equity (${lo.status})`
      : o.status === "summary_pending"
        ? "Summary to confirm"
        : "Open offer";
    out.push({
      key: `deal-${o.deal_id}`,
      tag: lo?.status === "pending" ? "Offer received" : "Negotiation",
      tone: lo?.status === "pending" ? "bg-warning-container text-on-warning-container" : "bg-primary-container text-on-primary-container",
      when: o.updated_at ? formatWhen(o.updated_at) : "",
      title: `${o.investor.short_name} · ${offerDetail}`,
      body:
        o.status === "summary_pending"
          ? "A deal summary is waiting for both of you to confirm."
          : lo?.status === "accepted"
            ? "Offer accepted — confirm and finalize the deal to generate a contract."
            : "Review offer terms, reply in chat, or counter in the deal room.",
      to: `/deals/${o.deal_id}`,
      cta: "Open deal room",
      sort: o.updated_at ? -new Date(o.updated_at).getTime() : 0,
    });
  }
  for (const c of data.contracts.filter((x) => x.startup.id === startupId)) {
    const base = { to: `/contracts/${c.id}`, key: `c-${c.id}` };
    if (c.on_hold) out.push({ ...base, key: `${base.key}-hold`, tag: "On hold", tone: "bg-error-container text-on-error-container", when: "", title: `${c.investor.full_name} · contract on hold`, body: "Payments are paused until the hold is cleared.", cta: "Inspect hold", sort: -Infinity });
    else if (c.status === "DRAFT") out.push({ ...base, key: `${base.key}-draft`, tag: "Contract draft", tone: "bg-secondary-container text-on-secondary-container", when: "", title: `${c.investor.full_name} · draft contract to review`, body: "Review clauses, make any edits, and approve the final draft.", cta: "Review draft", sort: -1 });
    else if (c.status === "PENDING_SIGNATURES") out.push({ ...base, key: `${base.key}-sign`, tag: "Signature", tone: "bg-surface-muted text-on-surface", when: "", title: `${c.investor.full_name} · contract to sign`, body: "Both parties need to sign before funding can start.", cta: "Review contract", sort: 0 });
    if (c.next_deadline?.due_at && !c.on_hold) {
      const d = c.next_deadline;
      out.push({ ...base, to: d.kind === "milestone" ? `${base.to}?tab=milestones` : base.to, key: `${base.key}-due`, tag: d.kind === "milestone" ? (d.overdue ? "Milestone overdue" : "Milestone due") : d.overdue ? "Payment overdue" : "Payment due", tone: d.overdue ? "bg-error-container text-on-error-container" : "bg-warning-container text-on-warning-container", when: `Due ${shortDate(d.due_at)}`, title: d.kind === "milestone" ? `Milestone ${d.seq}${c.current_milestone ? ` · ${c.current_milestone.title}` : ""}` : `${c.investor.full_name} · payment ${d.seq}`, body: d.kind === "milestone" ? "Submit evidence so the investor can review it." : "Waiting on the investor to send this payment.", cta: "Open contract", sort: d.overdue ? -1e15 : new Date(d.due_at as string).getTime() });
    }
  }
  return out.sort((a, b) => a.sort - b.sort);
}

function Breakdown({ s }: { s: StartupCard }) {
  const ask = s.funding_ask_minor ?? 0;
  const free = Math.max(0, s.raised_minor - s.held_minor - s.released_minor);
  const total = Math.max(ask, s.raised_minor, 1);
  const parts = [
    { key: "Released to you", v: s.released_minor, tone: "bg-primary" },
    { key: "Held until milestones", v: s.held_minor, tone: "bg-sky-blue" },
    { key: "Received, not yet allocated", v: free, tone: "bg-electric-blue" },
    { key: "Still to raise", v: Math.max(0, ask - s.raised_minor), tone: "bg-surface-muted" },
  ];
  return (
    <div className="flex flex-col gap-gutter-sm">
      <div className="flex h-3 w-full gap-[2px] overflow-hidden rounded-sm" role="img" aria-label={parts.map((p) => `${p.key} ${dollars(p.v)}`).join(", ")}>
        {parts.filter((p) => p.v > 0).map((p) => <div key={p.key} className={cn("h-full", p.tone)} style={{ width: `${(p.v / total) * 100}%` }} />)}
      </div>
      <ul className="grid grid-cols-1 gap-x-gutter-lg gap-y-1 text-body-sm tabular-nums sm:grid-cols-2">
        {parts.map((p) => (
          <li key={p.key} className="flex items-center justify-between gap-gutter-sm">
            <span className="inline-flex items-center gap-1.5 text-on-surface-muted"><span className={cn("inline-block h-2.5 w-2.5 rounded-sm border border-outline-variant", p.tone)} aria-hidden="true" />{p.key}</span>
            <span>{dollars(p.v)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Timeline({ items }: { items: TimelineMilestone[] }) {
  if (items.length === 0) return <p className="text-body-sm text-on-surface-muted">Milestones appear here once a contract is signed and funded.</p>;
  return (
    <ol className="divide-y divide-outline-variant">
      {items.map((m) => (
        <li key={m.id} className="flex flex-wrap items-center justify-between gap-gutter-sm py-2 text-body-sm tabular-nums">
          <span className="min-w-0"><span className="font-label text-label-md">M{m.seq}</span> · {m.title}</span>
          <span className="flex items-center gap-gutter-sm">
            <span className={cn(m.overdue ? "font-medium text-error" : "text-on-surface-muted")}>{m.overdue ? "Overdue · " : ""}{shortDate(m.due_at)}</span>
            <span>{dollars(m.release_amount_minor)}</span>
            <span className={cn("rounded-full px-2 py-0.5 font-label text-label-sm", MILESTONE_TONE[m.status] ?? "bg-surface-muted text-on-surface-muted")}>{MILESTONE_LABEL[m.status] ?? m.status}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}

function ContractRow({ c }: { c: ContractCard }) {
  const status = c.status as ContractStatus;
  return (
    <tr>
      <td className="px-gutter-lg py-3 font-mono">CR-{c.id.slice(0, 8).toUpperCase()}</td>
      <td className="px-gutter-md py-3 font-medium">{c.investor.full_name}</td>
      <td className="px-gutter-md py-3 text-on-surface-muted">{CONTRACT_STATUS[status] ?? c.status}{c.current_milestone && ` · Milestone ${c.current_milestone.seq}`}</td>
      <td className="px-gutter-md py-3 text-right font-medium">{dollars(c.amount_minor)}</td>
      <td className="px-gutter-md py-3 text-right">{dollars(c.funded_minor)}</td>
      <td className="px-gutter-md py-3">
        <span className={cn("rounded-full px-2 py-0.5 font-label text-label-sm", CONTRACT_TONE[status] ?? "bg-surface-muted")}>{CONTRACT_STATUS[status] ?? c.status}</span>
        {c.on_hold && <span className="ml-1 rounded-full bg-warning-container px-2 py-0.5 font-label text-label-sm text-on-warning-container">On hold</span>}
      </td>
      <td className="px-gutter-md py-3 text-on-surface-muted">{c.next_deadline?.due_at ? <span className={cn(c.next_deadline.overdue && "font-medium text-error")}>{shortDate(c.next_deadline.due_at)}</span> : "None"}</td>
      <td className="px-gutter-lg py-3 text-right"><Link to={`/contracts/${c.id}`} className="font-label text-label-md text-primary hover:underline">Open</Link></td>
    </tr>
  );
}

/**
 * Stitch v2_03: the founder's Fundraising Command Center. It is one continuous surface split by rules, not a stack of
 * separate cards: metric strip, trend and deal pipeline, funding breakdown beside upcoming actions, then the table.
 */
export function FounderDashboardPage() {
  const q = useFounderDashboard();
  const live = useDashboardLive("founder");
  const [picked, setPicked] = useState<string | null>(null);
  const data = q.data;
  const startup = useMemo(() => data?.startups.find((s) => s.id === picked) ?? data?.startups[0] ?? null, [data, picked]);

  if (q.isPending) return <Loading label="Loading your dashboard..." />;
  if (q.isError) return <Alert title="Your dashboard did not load">{dealMessage(q.error)} <button type="button" className="font-label text-label-lg underline" onClick={() => q.refetch()}>Try again</button></Alert>;
  const d = data!;

  if (!startup) {
    return (
      <div className="flex flex-col gap-gutter-lg">
        <Welcome fresh returning="" starter="You are set up as a founder. Create your startup, publish its pitch and meet investors. Your capital, deals and milestones will appear here." />
        <div className="flex max-w-[560px] flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-xl">
        <h1 className="font-headline text-headline-md">Fundraising command center</h1>
        <p className="text-body-md text-on-surface-muted">Create your first startup and publish its pitch. Your capital, deals and milestones will show up here.</p>
        <Link to="/startups/new" className="inline-flex min-h-[44px] w-fit items-center rounded bg-primary px-gutter-lg font-label text-label-lg text-on-primary hover:bg-primary-hover">Create your first pitch</Link>
        </div>
      </div>
    );
  }

  const ask = startup.funding_ask_minor;
  const remaining = ask === null ? null : Math.max(0, ask - startup.raised_minor);
  const contracts = d.contracts.filter((c) => c.startup.id === startup.id);
  const milestones = d.milestones_timeline.filter((m) => m.startup_id === startup.id);
  const actions = actionsFor(d, startup.id);
  const series = cumulative(d.funding_series);
  const openDeals = DEAL_STAGES.reduce((n, [key]) => n + (d.metrics.deals[key] ?? 0), 0);
  const maxDeals = Math.max(1, ...DEAL_STAGES.map(([key]) => d.metrics.deals[key] ?? 0));

  return (
    <div className="flex min-w-0 flex-col gap-gutter-lg">
      <Welcome fresh={false} returning={openDeals > 0 ? `You have ${openDeals} active deal${openDeals === 1 ? "" : "s"} in progress. Here is where your fundraise stands today.` : "Here is where your fundraise stands today."} starter="" />
      <header className="flex flex-wrap items-center justify-between gap-gutter-sm">
        <div className="flex flex-wrap items-center gap-gutter-md">
          <div>
            <h1 className="font-title text-title-md">Fundraising command center</h1>
            <p className="text-body-sm text-on-surface-muted">
              {startup.name}{startup.round?.round_type ? ` · ${startup.round.round_type}` : ` · ${STAGE_LABEL[startup.stage] ?? startup.stage}`}
              <span className={cn("ml-2 font-label text-label-sm", live === "open" ? "text-success" : "text-on-surface-muted")} role="status">{live === "open" ? "Live" : live === "closed" ? "Offline" : "Reconnecting..."}</span>
            </p>
          </div>
          {d.startups.length > 1 && (
            <>
              <label htmlFor="startup-selector" className="sr-only">Active startup</label>
              <select id="startup-selector" value={startup.id} onChange={(e) => setPicked(e.target.value)} className="min-h-9 rounded border border-outline-variant bg-surface pl-3 pr-8 font-label text-label-md">
                {d.startups.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            </>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-gutter-sm">
          <Link
            to={`/startups/${startup.id}/progress`}
            className="inline-flex min-h-10 items-center gap-1.5 rounded border border-outline-variant bg-surface-card px-gutter-md font-label text-label-md text-on-surface transition-colors hover:bg-surface-muted"
          >
            <Activity className="h-4 w-4 text-[#19A89A]" aria-hidden="true" /> View workspace progress
          </Link>
          <Link
            to={`/startups/${startup.id}/integrations`}
            className="inline-flex min-h-10 items-center gap-1.5 rounded border border-primary px-gutter-md font-label text-label-md text-primary transition-colors hover:bg-primary hover:text-on-primary"
          >
            <Settings className="h-4 w-4" aria-hidden="true" /> Configure Jira / Notion
          </Link>
          <Link to="/startups/new" className="inline-flex min-h-10 items-center gap-1.5 rounded bg-primary px-gutter-md font-label text-label-md text-on-primary hover:bg-primary-hover">
            <Plus className="h-[18px] w-[18px]" aria-hidden="true" /> New startup / pitch
          </Link>
        </div>
      </header>

      {startup.status !== "published" && (
        <Alert tone="info" title="Your pitch is not published">Investors cannot find this startup yet. <Link to={`/startups/${startup.id}`} className="font-label underline">Finish and publish it</Link>.</Alert>
      )}

      <div className="flex min-w-0 flex-col gap-gutter-lg tabular-nums">
        <dl className="rounded-md border border-outline-variant bg-surface-card grid grid-cols-2 divide-y divide-outline-variant sm:grid-cols-3 sm:divide-x sm:divide-y-0 lg:grid-cols-5" aria-label="Key fundraising metrics">
          <Metric label="Capital raised" value={dollars(startup.raised_minor)} note={startup.funding_progress_pct ? `${startup.funding_progress_pct}% of target` : "No target set"} tone="success" />
          <Metric label="Fundraising target" value={ask === null ? "Not set" : dollars(ask)} note={startup.equity_offered_pct ? `${startup.equity_offered_pct}% equity offered` : undefined} />
          <Metric label="Remaining" value={remaining === null ? "Not set" : dollars(remaining)} note={startup.round?.days_remaining != null ? `${startup.round.days_remaining} days left in the round` : undefined} />
          <Metric label="Committed investors" value={String(startup.committed_investors)} note={`${dollars(startup.committed_minor)} committed`} tone="primary" />
          <Metric label="Active deals" value={String(d.metrics.pending_offers)} note={`${dollars(usdOf(d.metrics.held_balance))} held in total`} />
        </dl>

        <div className="rounded-md border border-outline-variant bg-surface-card grid grid-cols-1 divide-y divide-outline-variant xl:grid-cols-12 xl:divide-x xl:divide-y-0">
          <Section className="xl:col-span-8" title="Fundraising trend" sub={`Cumulative capital received across all your startups · updated ${formatWhen(d.as_of)}`}>
            <TrendChart points={series} />
          </Section>
          <Section className="xl:col-span-4" title="Deal pipeline" sub={`${openDeals} deal${openDeals === 1 ? "" : "s"} in progress`}>
            <div className="flex flex-col gap-3.5">
              {DEAL_STAGES.map(([key, name]) => {
                const n = d.metrics.deals[key] ?? 0;
                return (
                  <div key={key} className="flex flex-col gap-1">
                    <div className="flex justify-between text-body-sm"><span className="font-medium">{name}</span><span className="text-on-surface-muted">{n}</span></div>
                    <Bar pct={(n / maxDeals) * 100} tone="bg-primary" label={`${name}: ${n}`} />
                  </div>
                );
              })}
            </div>
            {startup.pitch_views && <p className="text-body-sm text-on-surface-muted">{startup.pitch_views.views} pitch views from {startup.pitch_views.unique_viewers} investors in the last {startup.pitch_views.window_days} days.</p>}
          </Section>
        </div>

        <div className="rounded-md border border-outline-variant bg-surface-card grid grid-cols-1 divide-y divide-outline-variant xl:grid-cols-12 xl:divide-x xl:divide-y-0">
          <div className="divide-y divide-outline-variant xl:col-span-7">
            <Section title="Funding breakdown" sub={`Where the money for ${startup.name} sits`}><Breakdown s={startup} /></Section>
            <Section title="Milestones" sub="Release schedule across your active contracts" aside={<Link to="/milestones" className="inline-flex w-fit items-center gap-1 whitespace-nowrap rounded-md border border-primary px-gutter-md py-1.5 font-label text-label-md text-primary transition-colors hover:bg-primary hover:text-on-primary">All milestones →</Link>}>
              <Timeline items={milestones} />
            </Section>
          </div>
          <Section className="xl:col-span-5" title="Upcoming actions" sub="Signatures, investor responses and milestone work" aside={<span className="rounded bg-warning-container px-2 py-0.5 font-label text-label-sm text-on-warning-container">{actions.length} open</span>}>
            {actions.length === 0 ? (
              <p className="text-body-sm text-on-surface-muted">Nothing needs your attention right now.</p>
            ) : (
              <ul className="divide-y divide-outline-variant">
                {actions.map((a) => (
                  <li key={a.key} className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0">
                    <div className="flex items-center justify-between gap-2">
                      <span className={cn("rounded-full px-2 py-0.5 font-label text-label-sm", a.tone)}>{a.tag}</span>
                      <span className="text-body-sm text-on-surface-muted">{a.when}</span>
                    </div>
                    <p className="font-title text-title-md">{a.title}</p>
                    <p className="text-body-sm text-on-surface-muted">{a.body}</p>
                    <Link to={a.to} className="inline-flex w-fit items-center gap-1 whitespace-nowrap rounded-md border border-primary px-gutter-md py-1.5 font-label text-label-md text-primary transition-colors hover:bg-primary hover:text-on-primary">{a.cta} →</Link>
                  </li>
                ))}
              </ul>
            )}
          </Section>
        </div>

        <section aria-label="Contracts and offers" className="min-w-0 overflow-hidden rounded-md border border-outline-variant bg-surface-card">
          <div className="flex flex-wrap items-center justify-between gap-gutter-sm px-gutter-lg py-gutter-md">
            <div>
              <h2 className="font-headline text-headline-sm">Contracts</h2>
              <p className="text-body-sm text-on-surface-muted">Investor commitments, funded amounts and contract states</p>
            </div>
            <Link to="/contracts" className="inline-flex w-fit items-center gap-1 whitespace-nowrap rounded-md border border-primary px-gutter-md py-1.5 font-label text-label-md text-primary transition-colors hover:bg-primary hover:text-on-primary">All contracts →</Link>
          </div>
          {contracts.length === 0 ? (
            <p className="border-t border-outline-variant px-gutter-lg py-gutter-md text-body-sm text-on-surface-muted">No contracts yet. When you and an investor confirm a deal summary, the contract shows up here.</p>
          ) : (
            <div className="relative overflow-x-auto border-t border-outline-variant">
              <table className="w-full min-w-[820px] border-collapse text-left text-body-sm">
                <thead>
                  <tr className="border-b border-outline-variant bg-surface font-label text-label-sm uppercase text-on-surface-muted">
                    <th scope="col" className="px-gutter-lg py-3">Contract</th><th scope="col" className="px-gutter-md py-3">Investor</th><th scope="col" className="px-gutter-md py-3">Stage</th>
                    <th scope="col" className="px-gutter-md py-3 text-right">Amount</th><th scope="col" className="px-gutter-md py-3 text-right">Funded</th><th scope="col" className="px-gutter-md py-3">Status</th>
                    <th scope="col" className="px-gutter-md py-3">Next deadline</th><th scope="col" className="px-gutter-lg py-3 text-right"><span className="sr-only">Action</span></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-outline-variant">{contracts.map((c) => <ContractRow key={c.id} c={c} />)}</tbody>
              </table>
            </div>
          )}
        </section>

        <Section title="Recent activity" sub="The latest events across your deals and contracts">
          {d.activity.length === 0 ? (
            <p className="text-body-sm text-on-surface-muted">Activity appears here as investors and contracts move.</p>
          ) : (
            <ul className="divide-y divide-outline-variant">
              {d.activity.map((a, i) => (
                <li key={`${a.at}-${i}`} className="flex flex-wrap items-baseline justify-between gap-gutter-sm py-2 text-body-sm">
                  {/^\/(contracts|deals|startups|funding)\//.test(a.link) ? <Link to={a.link} className="text-on-surface hover:underline">{a.text}</Link> : <span>{a.text}</span>}
                  <span className="text-on-surface-muted">{formatWhen(a.at)}</span>
                </li>
              ))}
            </ul>
          )}
        </Section>
      </div>
    </div>
  );
}
