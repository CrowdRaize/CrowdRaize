import { ShieldCheck, ShieldAlert } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { cn } from "@/lib/cn";
import { ApiError } from "@/lib/api";
import { STATUS_LABEL as CONTRACT_STATUS } from "@/features/contracts/constants";
import type { ContractStatus, ContractSummary } from "@/features/contracts/types";
import { formatWhen } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { useAuthStore } from "@/stores/auth";
import { Metric, Section, Welcome } from "../components/Parts";
import { useAdminAudit, useAdminContracts, useAdminVerifications, useAuditVerify } from "../hooks";
import type { AuditEntry, VerificationItem } from "../types";

const COMMITTED: ContractStatus[] = ["AWAITING_FUNDING", "PARTIALLY_FUNDED", "COOLING_OFF", "ACTIVE", "DISPUTED"];
const STATUS_BAR: Record<ContractStatus, string> = {
  DRAFT: "bg-outline", PENDING_SIGNATURES: "bg-warning", AWAITING_FUNDING: "bg-sky-blue", PARTIALLY_FUNDED: "bg-electric-blue", COOLING_OFF: "bg-royal-blue/60",
  ACTIVE: "bg-primary", DISPUTED: "bg-error", COMPLETED: "bg-deep-navy", TERMINATED: "bg-surface-muted",
};
const NOTICE_AFTER_DAYS = 3; // onboarding/kyc.py NOTICE_AFTER_BUSINESS_DAYS

/** "contract.state_changed" -> "Contract state changed". */
const humanize = (action: string) => action.replace(/[._]/g, " ").replace(/^./, (c) => c.toUpperCase());

type Q = { isPending: boolean; isError: boolean; error: unknown; refetch: () => void };

/** One section's data: pending, a 403 that names the missing permission, any other failure with a retry, or the content. */
function Gate({ q, allowed, area, children }: { q: Q; allowed: boolean; area: string; children: ReactNode }) {
  if (!allowed) return <p className="text-body-sm text-on-surface-muted">Your admin role does not include the {area} permission, so this section is hidden.</p>;
  if (q.isPending) return <Loading />;
  if (q.isError) {
    const denied = q.error instanceof ApiError && q.error.status === 403;
    return (
      <p role="alert" className="text-body-sm text-error">
        {denied ? `You do not have the ${area} permission.` : "This section did not load."}{" "}
        {!denied && <button type="button" onClick={q.refetch} className="font-label text-label-lg underline">Try again</button>}
      </p>
    );
  }
  return <>{children}</>;
}

function attentionQueue({ contracts, cases }: { contracts: ContractSummary[]; cases: VerificationItem[] }) {
  const items = [
    ...contracts.filter((c) => c.on_hold).map((c) => ({ key: `h-${c.id}`, title: `CR-${c.id.slice(0, 8).toUpperCase()} · contract on hold`, body: `${c.startup.name}${c.hold_source ? ` · held by ${c.hold_source.replace(/_/g, " ")}` : ""}`, to: `/contracts/${c.id}`, cta: "Review hold" })),
    ...contracts.filter((c) => c.status === "DISPUTED" && !c.on_hold).map((c) => ({ key: `d-${c.id}`, title: `CR-${c.id.slice(0, 8).toUpperCase()} · under dispute`, body: `${c.startup.name} is frozen until the dispute is decided`, to: `/contracts/${c.id}`, cta: "Open contract" })),
    ...cases.filter((v) => v.status === "needs_review" && (v.business_days_waiting ?? 0) >= NOTICE_AFTER_DAYS).map((v) => ({ key: `v-${v.id}`, title: `Verification · ${v.user.full_name}`, body: `${v.user.role} waiting ${v.business_days_waiting} business days (notice after ${NOTICE_AFTER_DAYS})`, to: `/admin/verifications/${v.id}`, cta: "Review case" })),
  ];
  return items;
}

/**
 * Stitch v2_05: the Platform Operations Center. The API has no user, startup, deal or settlement totals and no
 * registration series (the admin module is not built), so this page shows what the admin endpoints do return:
 * contracts, the verification queue and the audit log. Each section checks the admin's permission first.
 */
export function AdminDashboardPage() {
  const admin = useAuthStore((s) => s.me?.admin);
  const has = (area: string) => !!admin && (admin.is_super_admin || admin.permissions.includes(area));
  const contractsQ = useAdminContracts(has("contracts"));
  const casesQ = useAdminVerifications(has("kyc"));
  const auditQ = useAdminAudit(has("audit"));
  const verifyQ = useAuditVerify(has("audit"));

  const contracts = contractsQ.data?.results ?? [];
  const moreContracts = !!contractsQ.data?.next_cursor;
  const cases = casesQ.data?.results ?? [];
  const audit = auditQ.data?.results ?? [];
  const count = (pred: (c: ContractSummary) => boolean) => contracts.filter(pred).length;
  const inView = (n: number) => (moreContracts ? `${n}+` : String(n));
  const needsReview = cases.filter((v) => v.status === "needs_review").length;
  const oldest = Math.max(0, ...cases.map((v) => v.business_days_waiting ?? 0));
  const queue = attentionQueue({ contracts, cases });
  const byStatus = (Object.keys(CONTRACT_STATUS) as ContractStatus[]).map((s) => ({ s, n: count((c) => c.status === s) })).filter((x) => x.n > 0);
  const lastSeq = audit[0]?.seq;
  const chain = verifyQ.data;

  return (
    <div className="flex flex-col gap-gutter-lg">
      <Welcome fresh={false} returning={queue.length > 0 ? `${queue.length} item${queue.length === 1 ? "" : "s"} in the monitoring queue need action.` : "The monitoring queue is clear. Contracts, verifications and audit events are summarised below."} starter="" />
      <header className="flex flex-wrap items-center justify-between gap-gutter-sm">
        <div>
          <h1 className="font-title text-title-md">Platform operations center</h1>
          <p className="text-body-sm text-on-surface-muted">Contracts, identity verification and audit events you can see with your admin permissions</p>
        </div>
        {has("audit") && chain && (
          <span className={cn("inline-flex items-center gap-1.5 rounded-full px-3 py-1 font-label text-label-sm", chain.valid ? "bg-success-container text-on-success-container" : "bg-error-container text-on-error-container")} role="status">
            {chain.valid ? <ShieldCheck className="h-4 w-4" aria-hidden="true" /> : <ShieldAlert className="h-4 w-4" aria-hidden="true" />}
            {chain.valid ? `Audit chain intact (${chain.checked.toLocaleString("en-US")} events checked)` : `Audit chain broken at event ${chain.first_invalid_seq}`}
          </span>
        )}
      </header>

      <div className="flex flex-col gap-gutter-lg tabular-nums">
        <dl className="rounded-md border border-outline-variant bg-surface-card grid grid-cols-2 divide-y divide-outline-variant sm:grid-cols-3 sm:divide-x sm:divide-y-0 lg:grid-cols-6" aria-label="Platform operational metrics">
          <Metric label="Contracts" value={has("contracts") && contractsQ.data ? inView(contracts.length) : "Not available"} note={moreContracts ? "Latest 100 shown" : undefined} />
          <Metric label="Active contracts" value={has("contracts") && contractsQ.data ? inView(count((c) => COMMITTED.includes(c.status))) : "Not available"} note="Signed and not ended" />
          <Metric label="On hold" value={has("contracts") && contractsQ.data ? inView(count((c) => c.on_hold)) : "Not available"} note="Compliance or admin hold" tone={count((c) => c.on_hold) > 0 ? "primary" : undefined} />
          <Metric label="Under dispute" value={has("contracts") && contractsQ.data ? inView(count((c) => c.status === "DISPUTED")) : "Not available"} />
          <Metric label="Verification queue" value={has("kyc") && casesQ.data ? String(cases.length) : "Not available"} note={has("kyc") && casesQ.data ? `${needsReview} need a human review` : undefined} />
          <Metric label="Audit events" value={has("audit") && lastSeq !== undefined ? lastSeq.toLocaleString("en-US") : "Not available"} note="Since the log began" />
        </dl>

        <div className="rounded-md border border-outline-variant bg-surface-card grid grid-cols-1 divide-y divide-outline-variant xl:grid-cols-12 xl:divide-x xl:divide-y-0">
          <Section className="xl:col-span-8" title="Contract status distribution" sub={moreContracts ? "Across the latest 100 contracts" : "Across all contracts"}>
            <Gate q={contractsQ} allowed={has("contracts")} area="contracts">
              {contracts.length === 0 ? (
                <p className="text-body-sm text-on-surface-muted">No contracts exist yet.</p>
              ) : (
                <div className="flex flex-col gap-gutter-sm">
                  <div className="flex h-3 w-full gap-[2px] overflow-hidden rounded-sm" role="img" aria-label={byStatus.map((x) => `${CONTRACT_STATUS[x.s]} ${x.n}`).join(", ")}>
                    {byStatus.map((x) => <div key={x.s} className={cn("h-full", STATUS_BAR[x.s])} style={{ width: `${(x.n / contracts.length) * 100}%` }} />)}
                  </div>
                  <ul className="grid grid-cols-2 gap-x-gutter-lg gap-y-1 text-body-sm sm:grid-cols-3">
                    {byStatus.map((x) => (
                      <li key={x.s} className="flex items-center justify-between gap-gutter-sm">
                        <span className="inline-flex items-center gap-1.5 text-on-surface-muted"><span className={cn("inline-block h-2.5 w-2.5 rounded-sm border border-outline-variant", STATUS_BAR[x.s])} aria-hidden="true" />{CONTRACT_STATUS[x.s]}</span>
                        <span>{x.n}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </Gate>
          </Section>
          <Section
            className="xl:col-span-4"
            title="Identity verification"
            sub="People waiting for approval"
            aside={has("kyc") ? <Link to="/admin/verifications" className="font-label text-label-md text-primary hover:underline">Open queue →</Link> : undefined}
          >
            <Gate q={casesQ} allowed={has("kyc")} area="kyc">
              <dl className="flex flex-col gap-1 text-body-sm">
                <div className="flex justify-between"><dt className="text-on-surface-muted">Auto-checked, awaiting sign-off</dt><dd>{cases.length - needsReview}</dd></div>
                <div className="flex justify-between"><dt className="text-on-surface-muted">Need a human review</dt><dd className="font-medium">{needsReview}</dd></div>
                <div className="flex justify-between"><dt className="text-on-surface-muted">Longest wait</dt><dd className={cn(oldest >= NOTICE_AFTER_DAYS && "font-medium text-error")}>{oldest} business day{oldest === 1 ? "" : "s"}</dd></div>
              </dl>
            </Gate>
          </Section>
        </div>

        <div className="rounded-md border border-outline-variant bg-surface-card grid grid-cols-1 divide-y divide-outline-variant xl:grid-cols-12 xl:divide-x xl:divide-y-0">
          <Section className="xl:col-span-7" title="Operational monitoring queue" sub="Holds, disputes and overdue verifications" aside={<span className="rounded bg-warning-container px-2 py-0.5 font-label text-label-sm text-on-warning-container">{queue.length} item{queue.length === 1 ? "" : "s"} require action</span>}>
            {!has("contracts") && !has("kyc") ? (
              <p className="text-body-sm text-on-surface-muted">Your admin role has neither the contracts nor the kyc permission.</p>
            ) : queue.length === 0 ? (
              <p className="text-body-sm text-on-surface-muted">Nothing needs action right now.</p>
            ) : (
              <ul className="divide-y divide-outline-variant">
                {queue.map((i) => (
                  <li key={i.key} className="flex flex-wrap items-center justify-between gap-gutter-sm py-3 first:pt-0 last:pb-0">
                    <div>
                      <p className="font-title text-title-md">{i.title}</p>
                      <p className="text-body-sm text-on-surface-muted">{i.body}</p>
                    </div>
                    {i.to && <Link to={i.to} className="inline-flex w-fit items-center gap-1 whitespace-nowrap rounded-md border border-primary px-gutter-md py-1.5 font-label text-label-md text-primary transition-colors hover:bg-primary hover:text-on-primary">{i.cta} →</Link>}
                  </li>
                ))}
              </ul>
            )}
          </Section>
          <Section className="xl:col-span-5" title="Platform activity" sub="The latest audited events">
            <Gate q={auditQ} allowed={has("audit")} area="audit">
              <ul className="divide-y divide-outline-variant">
                {audit.slice(0, 8).map((a: AuditEntry) => (
                  <li key={a.seq} className="flex flex-wrap items-baseline justify-between gap-gutter-sm py-2 text-body-sm">
                    <span>{humanize(a.action)}{a.target_type && <span className="text-on-surface-muted"> · {a.target_type}</span>}</span>
                    <span className="text-on-surface-muted">{formatWhen(a.ts)}</span>
                  </li>
                ))}
                {audit.length === 0 && <li className="py-2 text-body-sm text-on-surface-muted">No events yet.</li>}
              </ul>
            </Gate>
          </Section>
        </div>

        <section aria-label="Administrative audit log" className="rounded-md border border-outline-variant bg-surface-card overflow-hidden">
          <div className="px-gutter-lg py-gutter-md">
            <h2 className="font-headline text-headline-sm">Administrative audit log</h2>
            <p className="text-body-sm text-on-surface-muted">Recent compliance, verification and settlement events, newest first</p>
          </div>
          <div className="border-t border-outline-variant">
            <Gate q={auditQ} allowed={has("audit")} area="audit">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[720px] border-collapse text-left text-body-sm">
                  <thead>
                    <tr className="border-b border-outline-variant bg-surface font-label text-label-sm uppercase text-on-surface-muted">
                      <th scope="col" className="px-gutter-lg py-3">Event ID</th><th scope="col" className="px-gutter-md py-3">Event</th><th scope="col" className="px-gutter-md py-3">Entity</th>
                      <th scope="col" className="px-gutter-md py-3">Actor</th><th scope="col" className="px-gutter-md py-3">Timestamp</th><th scope="col" className="px-gutter-lg py-3 text-right"><span className="sr-only">Action</span></th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-outline-variant">
                    {audit.map((a) => (
                      <tr key={a.seq}>
                        <td className="px-gutter-lg py-3 font-mono">AUD-{a.seq}</td>
                        <td className="px-gutter-md py-3">{humanize(a.action)}</td>
                        <td className="px-gutter-md py-3 text-on-surface-muted">{a.target_type ? `${a.target_type}${a.target_id ? ` ${a.target_id.slice(0, 8)}` : ""}` : "None"}</td>
                        <td className="px-gutter-md py-3 text-on-surface-muted">{a.actor_role ?? "system"}</td>
                        <td className="px-gutter-md py-3 text-on-surface-muted">{new Date(a.ts).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" })}</td>
                        <td className="px-gutter-lg py-3 text-right">{a.target_type === "contract" && a.target_id && <Link to={`/contracts/${a.target_id}`} className="font-label text-label-md text-primary hover:underline">Inspect</Link>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Gate>
          </div>
        </section>
      </div>
    </div>
  );
}
