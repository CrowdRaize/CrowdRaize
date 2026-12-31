import { AlertOctagon, AlertTriangle, CheckCircle2, Compass, HelpCircle } from "lucide-react";
import { Link } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { cn } from "@/lib/cn";
import { STATUS_LABEL as CONTRACT_STATUS, STATUS_TONE as CONTRACT_TONE } from "@/features/contracts/constants";
import type { ContractStatus } from "@/features/contracts/types";
import { dealMessage } from "@/features/deals/errors";
import { formatWhen } from "@/features/platform/format";
import { INDUSTRY_LABEL } from "@/features/startups/constants";
import { Loading } from "@/features/startups/components/LoadState";
import { Bar, Metric, Section, Welcome } from "../components/Parts";
import { dollars, shortDate, usdOf } from "../format";
import { useDashboardLive, useInvestorDashboard } from "../hooks";
import type { Health, Investment } from "../types";

const DEAL_STAGES = [
  ["open", "Negotiating"],
  ["summary_pending", "Summary under review"],
  ["agreed", "Agreed"],
  ["contracting", "Contracting"],
] as const;

const HEALTH: Record<Health, { label: string; tone: string; Icon: typeof CheckCircle2 }> = {
  on_track: { label: "On track", tone: "bg-success-container text-on-success-container", Icon: CheckCircle2 },
  at_risk: { label: "At risk", tone: "bg-warning-container text-on-warning-container", Icon: AlertTriangle },
  off_track: { label: "Off track", tone: "bg-error-container text-on-error-container", Icon: AlertOctagon },
  unknown: { label: "No progress data", tone: "bg-surface-muted text-on-surface-muted", Icon: HelpCircle },
};
const SECTOR_TONES = ["bg-primary", "bg-sky-blue", "bg-electric-blue", "bg-deep-navy", "bg-outline"];
const UNFUNDED = ["AWAITING_FUNDING", "PARTIALLY_FUNDED"];

type Attention = { key: string; tag: string; tone: string; when: string; title: string; body: string; to: string; cta: string; sort: number };

/** What the investor should do next, from investments, pending contracts, and active deals. */
function attention(
  items: Investment[],
  pendingContracts: NonNullable<import("../types").InvestorDashboard["pending_contracts"]>,
  activeDeals: NonNullable<import("../types").InvestorDashboard["active_deals"]>,
): Attention[] {
  const out: Attention[] = [];
  for (const c of pendingContracts) {
    out.push({
      key: `${c.contract_id}-draft`,
      to: `/contracts/${c.contract_id}`,
      tag: c.status === "DRAFT" ? "Contract draft" : "Signature",
      tone: c.status === "DRAFT" ? "bg-secondary-container text-on-secondary-container" : "bg-surface-muted text-on-surface",
      when: formatWhen(c.updated_at),
      title: `${c.startup.name} · ${c.status === "DRAFT" ? "draft contract ready" : "contract to sign"}`,
      body:
        c.status === "DRAFT"
          ? `${dollars(c.amount_minor)}${c.equity_pct ? ` for ${c.equity_pct}% equity` : ""}. Review clauses and approve the final draft.`
          : "Both parties need to sign before funding starts.",
      cta: c.status === "DRAFT" ? "Review contract draft" : "Review contract",
      sort: -1,
    });
  }
  for (const dl of activeDeals) {
    const lo = dl.latest_offer;
    out.push({
      key: `deal-${dl.deal_id}`,
      to: `/deals/${dl.deal_id}`,
      tag: lo?.status === "pending" && lo.proposed_by === "founder" ? "Counter offer" : dl.status === "summary_pending" ? "Confirm deal" : "Active deal",
      tone: "bg-primary-container text-on-primary-container",
      when: formatWhen(dl.updated_at),
      title: `${dl.startup.name} · ${lo ? `${dollars(lo.investment_amount_minor)} for ${lo.equity_pct}% equity (${lo.status})` : "Negotiation in progress"}`,
      body:
        dl.status === "summary_pending"
          ? "Final terms are waiting for mutual confirmation to generate the contract."
          : lo?.status === "accepted"
            ? "Offer accepted — confirm and finalize the deal to move to Contracts."
            : "Continue messaging and negotiating terms with the founder.",
      cta: "Open deal room",
      sort: 1,
    });
  }
  for (const i of items) {
    const to = `/contracts/${i.contract_id}`;
    const pay = `/contracts/${i.contract_id}/funding`;
    const name = i.startup.name;
    if (i.on_hold) out.push({ key: `${i.contract_id}-hold`, to, tag: "On hold", tone: "bg-error-container text-on-error-container", when: "", title: `${name} · contract on hold`, body: "Payments and changes are paused until the hold is cleared.", cta: "Inspect hold", sort: -Infinity });
    const d = i.next_deadline;
    if (d?.due_at && !i.on_hold) {
      const phase = d.kind === "phase";
      out.push({
        key: `${i.contract_id}-due`, tag: phase ? (d.overdue ? "Payment overdue" : "Payment due") : d.overdue ? "Review overdue" : "Milestone due",
        tone: d.overdue ? "bg-error-container text-on-error-container" : "bg-warning-container text-on-warning-container", when: `${d.overdue ? "Was due" : "Due"} ${shortDate(d.due_at)}`,
        title: phase ? `${name} · payment ${d.seq}` : `${name} · milestone ${d.seq}${i.next_milestone ? `: ${i.next_milestone.title}` : ""}`,
        body: phase ? "Fund this payment by ACH to keep the contract on schedule." : i.next_milestone?.status === "submitted" ? "Evidence was submitted. Review it to release the payment." : "The founder is working on this milestone.",
        to: phase ? pay : `${to}?tab=milestones`, cta: phase ? "Pay by ACH" : "Open milestone", sort: d.overdue ? -1e15 : new Date(d.due_at as string).getTime(),
      });
    } else if (UNFUNDED.includes(i.status) && !i.on_hold) {
      out.push({ key: `${i.contract_id}-fund`, tag: "Funding", tone: "bg-primary-container text-on-primary-container", when: "", to: pay, title: `${name} · waiting for your payment`, body: "This contract is signed and waiting to be funded.", cta: "Fund this contract", sort: 1e14 });
    }
    if (i.status === "PENDING_SIGNATURES") out.push({ key: `${i.contract_id}-sign`, to, tag: "Signature", tone: "bg-surface-muted text-on-surface", when: "", title: `${name} · contract to sign`, body: "Both parties need to sign before funding starts.", cta: "Review contract", sort: 0 });
  }
  return out.sort((a, b) => a.sort - b.sort);
}

/**
 * Stitch v2_04: the investor's Investment Intelligence Workspace, as one continuous surface split by rules. The API has
 * no commitments time series, industry feed or activity feed, so those panels are replaced by what it does return: the
 * capital position, allocation by sector, portfolio health and the next actions.
 */
export function InvestorDashboardPage() {
  const q = useInvestorDashboard();
  const live = useDashboardLive("investor");

  if (q.isPending) return <Loading label="Loading your dashboard..." />;
  if (q.isError) return <Alert title="Your dashboard did not load">{dealMessage(q.error)} <button type="button" className="font-label text-label-lg underline" onClick={() => q.refetch()}>Try again</button></Alert>;
  const d = q.data;
  const m = d.metrics;
  const items = d.investments;
  const committed = usdOf(m.committed);
  const deployed = usdOf(m.deployed);
  const pendingFunding = items.filter((i) => UNFUNDED.includes(i.status)).reduce((n, i) => n + Math.max(0, i.amount_minor - i.deployed_minor), 0);
  const unfundedCount = items.filter((i) => UNFUNDED.includes(i.status)).length;
  const actions = attention(items, d.pending_contracts ?? [], d.active_deals ?? []);
  const maxDeals = Math.max(1, ...DEAL_STAGES.map(([k]) => m.deals[k] ?? 0));

  const bySector = new Map<string, number>();
  for (const i of items) bySector.set(i.startup.industry, (bySector.get(i.startup.industry) ?? 0) + i.amount_minor);
  const sectors = [...bySector.entries()].sort((a, b) => b[1] - a[1]);
  const sectorTotal = sectors.reduce((n, [, v]) => n + v, 0);

  const heldVal = usdOf(m.held_balance);
  const releasedVal = usdOf(m.released);
  const refundedVal = usdOf(m.refunded);
  const unallocatedVal = Math.max(0, committed - heldVal - releasedVal - refundedVal);
  const position = [
    { key: "Held until milestones", v: heldVal, tone: "bg-sky-blue" },
    { key: "Released to founders", v: releasedVal, tone: "bg-primary" },
    { key: "Refunded to you", v: refundedVal, tone: "bg-outline" },
    { key: "Remaining committed", v: unallocatedVal, tone: "bg-surface-muted" },
  ];
  const positionTotal = Math.max(heldVal + releasedVal + refundedVal + unallocatedVal, 1);
  const roi = m.roi_pct.USD;

  return (
    <div className="flex flex-col gap-gutter-lg">
      <Welcome
        fresh={items.length === 0 && m.active_deals === 0}
        returning={actions.length > 0 ? `${actions.length} item${actions.length === 1 ? "" : "s"} need${actions.length === 1 ? "s" : ""} your attention across your portfolio.` : "Your portfolio is up to date. Nothing needs your attention right now."}
        starter="Explore startups, open a deal room and negotiate terms. Once a deal becomes a contract, your capital and milestones are tracked here."
      />
      <header className="flex flex-wrap items-center justify-between gap-gutter-sm">
        <div>
          <h1 className="font-title text-title-md">Investment intelligence workspace</h1>
          <p className="text-body-sm text-on-surface-muted">
            Your portfolio across {m.startups_count} startup{m.startups_count === 1 ? "" : "s"} · updated {formatWhen(d.as_of)}
            <span className={cn("ml-2 font-label text-label-sm", live === "open" ? "text-success" : "text-on-surface-muted")} role="status">{live === "open" ? "Live" : live === "closed" ? "Offline" : "Reconnecting..."}</span>
          </p>
        </div>
        <Link to="/discover" className="inline-flex min-h-10 items-center gap-1.5 rounded bg-primary px-gutter-md font-label text-label-md text-on-primary hover:bg-primary-hover">
          <Compass className="h-[18px] w-[18px]" aria-hidden="true" /> Explore startups
        </Link>
      </header>

      <div className="flex flex-col gap-gutter-lg tabular-nums">
        <dl className="rounded-md border border-outline-variant bg-surface-card grid grid-cols-2 divide-y divide-outline-variant sm:grid-cols-3 sm:divide-x sm:divide-y-0 lg:grid-cols-5" aria-label="Investor portfolio metrics">
          <Metric label="Committed capital" value={dollars(committed)} note={`${dollars(usdOf(m.held_balance))} held in tranches`} />
          <Metric label="Paid in so far" value={dollars(deployed)} note={committed > 0 ? `${((deployed / committed) * 100).toFixed(1)}% of committed` : undefined} tone="primary" />
          <Metric label="Active investments" value={String(m.active_contracts)} note={m.awaiting_my_review > 0 ? `${m.awaiting_my_review} milestone review${m.awaiting_my_review === 1 ? "" : "s"} open` : "No reviews waiting"} />
          <Metric label="Active deals" value={String(m.active_deals)} note="In negotiation" />
          <Metric label="Pending funding" value={dollars(pendingFunding)} note={unfundedCount ? `${unfundedCount} contract${unfundedCount === 1 ? "" : "s"} to fund` : "Nothing to fund"} />
        </dl>

        <div className="rounded-md border border-outline-variant bg-surface-card grid grid-cols-1 divide-y divide-outline-variant xl:grid-cols-12 xl:divide-x xl:divide-y-0">
          <Section className="xl:col-span-8" title="Capital position" sub="Where the money you committed is right now">
            {committed === 0 ? (
              <p className="rounded bg-surface-muted p-gutter-md text-body-sm text-on-surface-muted">Nothing is committed yet. When a deal you agree becomes a contract, your capital shows up here.</p>
            ) : (
              <div className="flex flex-col gap-gutter-sm">
                <div className="flex h-3 w-full gap-[2px] overflow-hidden rounded-sm" role="img" aria-label={position.map((p) => `${p.key} ${dollars(p.v)}`).join(", ")}>
                  {position.filter((p) => p.v > 0).map((p) => <div key={p.key} className={cn("h-full", p.tone)} style={{ width: `${(p.v / positionTotal) * 100}%` }} />)}
                </div>
                <ul className="grid grid-cols-1 gap-x-gutter-lg gap-y-1 text-body-sm sm:grid-cols-2">
                  {position.map((p) => (
                    <li key={p.key} className="flex items-center justify-between gap-gutter-sm">
                      <span className="inline-flex items-center gap-1.5 text-on-surface-muted"><span className={cn("inline-block h-2.5 w-2.5 rounded-sm", p.tone)} aria-hidden="true" />{p.key}</span>
                      <span>{dollars(p.v)}</span>
                    </li>
                  ))}
                </ul>
                <dl className="mt-gutter-xs grid grid-cols-1 gap-x-gutter-lg gap-y-1 border-t border-outline-variant pt-gutter-sm text-body-sm sm:grid-cols-3">
                  <div className="flex justify-between"><dt className="text-on-surface-muted">Platform fees paid</dt><dd>{dollars(usdOf(m.fees_paid))}</dd></div>
                  <div className="flex justify-between"><dt className="text-on-surface-muted">Returns received</dt><dd>{dollars(usdOf(m.total_returns))}</dd></div>
                  <div className="flex justify-between"><dt className="text-on-surface-muted">Return on paid-in</dt><dd className={cn(roi && Number(roi) > 0 && "text-success")}>{roi ? `${roi}%` : "0.00%"}</dd></div>
                </dl>
              </div>
            )}
          </Section>
          <Section className="xl:col-span-4" title="Portfolio allocation" sub="Committed capital by industry">
            {sectors.length === 0 ? (
              <p className="text-body-sm text-on-surface-muted">No investments yet.</p>
            ) : (
              <ul className="flex flex-col gap-3.5">
                {sectors.map(([industry, v], idx) => {
                  const pct = sectorTotal ? (v / sectorTotal) * 100 : 0;
                  return (
                    <li key={industry} className="flex flex-col gap-1">
                      <div className="flex justify-between text-body-sm"><span className="font-medium">{INDUSTRY_LABEL[industry] ?? industry}</span><span className="text-on-surface-muted">{pct.toFixed(0)}% · {dollars(v)}</span></div>
                      <Bar pct={pct} tone={SECTOR_TONES[Math.min(idx, SECTOR_TONES.length - 1)]!} label={`${INDUSTRY_LABEL[industry] ?? industry}: ${pct.toFixed(0)} percent`} />
                    </li>
                  );
                })}
              </ul>
            )}
          </Section>
        </div>

        <div className="rounded-md border border-outline-variant bg-surface-card grid grid-cols-1 divide-y divide-outline-variant xl:grid-cols-12 xl:divide-x xl:divide-y-0">
          <div className="divide-y divide-outline-variant xl:col-span-5">
            <Section title="Active deal pipeline" sub="Deals by negotiation stage" aside={<Link to="/deals" className="inline-flex w-fit items-center gap-1 whitespace-nowrap rounded-md border border-primary px-gutter-md py-1.5 font-label text-label-md text-primary transition-colors hover:bg-primary hover:text-on-primary">Manage deals →</Link>}>
              <div className="flex flex-col gap-3.5">
                {DEAL_STAGES.map(([key, name]) => {
                  const n = m.deals[key] ?? 0;
                  return (
                    <div key={key} className="flex flex-col gap-1">
                      <div className="flex justify-between text-body-sm"><span className="font-medium">{name}</span><span className="text-on-surface-muted">{n}</span></div>
                      <Bar pct={(n / maxDeals) * 100} tone="bg-primary" label={`${name}: ${n}`} />
                    </div>
                  );
                })}
              </div>
            </Section>
            <Section title="Portfolio health" sub="From the founders' progress tracking">
              <div className="flex flex-wrap gap-gutter-sm">
                {(Object.keys(HEALTH) as Health[]).map((h) => (
                  <span key={h} className={cn("rounded-full px-2.5 py-1 font-label text-label-sm", HEALTH[h].tone)}>{HEALTH[h].label}: {d.portfolio_health.counts[h] ?? 0}</span>
                ))}
              </div>
            </Section>
          </div>
          <Section className="xl:col-span-7" title="Needs your attention" sub="Payments, reviews and holds across your investments" aside={<span className="rounded bg-warning-container px-2 py-0.5 font-label text-label-sm text-on-warning-container">{actions.length} open</span>}>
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

        <section aria-label="Investment portfolio" className="rounded-md border border-outline-variant bg-surface-card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-gutter-sm px-gutter-lg py-gutter-md">
            <div>
              <h2 className="font-headline text-headline-sm">Investment portfolio</h2>
              <p className="text-body-sm text-on-surface-muted">Commitments, held balances and where each contract stands</p>
            </div>
            <Link to="/contracts" className="inline-flex w-fit items-center gap-1 whitespace-nowrap rounded-md border border-primary px-gutter-md py-1.5 font-label text-label-md text-primary transition-colors hover:bg-primary hover:text-on-primary">All contracts →</Link>
          </div>
          {items.length === 0 ? (
            <p className="border-t border-outline-variant px-gutter-lg py-gutter-md text-body-sm text-on-surface-muted">No investments yet. <Link to="/discover" className="font-label underline">Explore startups</Link> to find your first deal.</p>
          ) : (
            <div className="overflow-x-auto border-t border-outline-variant">
              <table className="w-full min-w-[820px] border-collapse text-left text-body-sm">
                <thead>
                  <tr className="border-b border-outline-variant bg-surface font-label text-label-sm uppercase text-on-surface-muted">
                    <th scope="col" className="px-gutter-lg py-3">Startup</th><th scope="col" className="px-gutter-md py-3">Industry</th>
                    <th scope="col" className="px-gutter-md py-3 text-right">Committed</th><th scope="col" className="px-gutter-md py-3 text-right">Paid in</th><th scope="col" className="px-gutter-md py-3 text-right">Held</th>
                    <th scope="col" className="px-gutter-md py-3">Status</th><th scope="col" className="px-gutter-md py-3">Health</th><th scope="col" className="px-gutter-lg py-3 text-right"><span className="sr-only">Action</span></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-outline-variant">
                  {items.map((i) => {
                    const status = i.status as ContractStatus;
                    return (
                      <tr key={i.contract_id}>
                        <td className="px-gutter-lg py-3 font-medium">{i.startup.name}</td>
                        <td className="px-gutter-md py-3 text-on-surface-muted">{INDUSTRY_LABEL[i.startup.industry] ?? i.startup.industry}</td>
                        <td className="px-gutter-md py-3 text-right font-medium">{dollars(i.amount_minor)}</td>
                        <td className="px-gutter-md py-3 text-right">{dollars(i.deployed_minor)}</td>
                        <td className="px-gutter-md py-3 text-right">{dollars(i.held_minor)}</td>
                        <td className="px-gutter-md py-3">
                          <span className={cn("rounded-full px-2 py-0.5 font-label text-label-sm", CONTRACT_TONE[status] ?? "bg-surface-muted")}>{CONTRACT_STATUS[status] ?? i.status}</span>
                          {i.on_hold && <span className="ml-1 rounded-full bg-warning-container px-2 py-0.5 font-label text-label-sm text-on-warning-container">On hold</span>}
                        </td>
                        <td className="px-gutter-md py-3">
                          {(() => {
                            const h = HEALTH[i.indicator];
                            const HIcon = h.Icon;
                            return (
                              <div className="flex flex-wrap items-center gap-2">
                                <span className={cn("inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-label text-label-sm", h.tone)}>
                                  <HIcon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                                  <span>{h.label}</span>
                                </span>
                                <Link to={`/startups/${i.startup.id}/progress`} className="font-label text-label-sm text-primary hover:underline">
                                  Progress →
                                </Link>
                              </div>
                            );
                          })()}
                        </td>
                        <td className="px-gutter-lg py-3 text-right"><Link to={`/contracts/${i.contract_id}`} className="font-label text-label-md text-primary hover:underline">Open</Link></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
