import { ArrowRight, CheckCircle2, ChevronDown, FileCheck2, Sparkles } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import { AiGeneratedLabel } from "@/features/platform/components/AiGeneratedLabel";
import { Loading } from "@/features/startups/components/LoadState";
import { formatUsd } from "@/features/startups/money";
import { dealMessage } from "../errors";
import { useConfirmSummary, useCreateSummary, useRequestChanges, useSummary, useTermSheet } from "../hooks";
import { displayTerm, termLabel } from "../terms";
import type { DealDetail, Finding, Summary } from "../types";

const SEVERITY = {
  high: "bg-error-container text-on-error-container",
  medium: "bg-warning-container text-on-warning-container",
  low: "bg-surface-muted text-on-surface-muted",
} as const;

function Findings({ items }: { items: Finding[] }) {
  if (items.length === 0) return null;
  return (
    <ul className="flex flex-col gap-gutter-xs">
      {items.map((f) => (
        <li key={`${f.id}-${f.message}`} className="flex flex-col gap-1 rounded border border-outline-variant bg-surface p-gutter-sm text-body-sm">
          <div className="flex flex-wrap items-center gap-gutter-xs">
            <span className={cn("rounded-full px-2 py-0.5 font-label text-label-sm", SEVERITY[f.severity])}>{f.severity}</span>
            {f.blocking && <span className="font-label text-label-sm text-error">Must be fixed before you can confirm</span>}
            {f.term_keys.length > 0 && <span className="text-label-sm text-on-surface-muted">{f.term_keys.map(termLabel).join(", ")}</span>}
          </div>
          <p>{f.message}</p>
          {f.ai_generated && <AiGeneratedLabel />}
        </li>
      ))}
    </ul>
  );
}

function FeeTable({ fees }: { fees: NonNullable<Summary["fees"]> }) {
  return (
    <dl className="grid grid-cols-1 gap-x-gutter-lg gap-y-1 text-body-sm tabular-nums sm:grid-cols-2">
      <div className="flex justify-between">
        <dt className="text-on-surface-muted">Investor platform fee ({fees.investor_fee_pct}%)</dt>
        <dd>{formatUsd(fees.totals.investor_fee_minor)}</dd>
      </div>
      <div className="flex justify-between">
        <dt className="text-on-surface-muted">Investor total payable</dt>
        <dd className="font-label">{formatUsd(fees.totals.investor_total_payable_minor)}</dd>
      </div>
      <div className="flex justify-between">
        <dt className="text-on-surface-muted">Founder platform fee ({fees.founder_fee_pct}%)</dt>
        <dd>{formatUsd(fees.totals.founder_fee_minor)}</dd>
      </div>
      <div className="flex justify-between">
        <dt className="text-on-surface-muted">Founder net after fees</dt>
        <dd className="font-label">{formatUsd(fees.totals.founder_net_total_minor)}</dd>
      </div>
    </dl>
  );
}

function SummaryView({ deal, s }: { deal: DealDetail; s: Summary }) {
  const confirm = useConfirmSummary(deal.id);
  const changes = useRequestChanges(deal.id);
  const [asking, setAsking] = useState(false);
  const [message, setMessage] = useState("");
  const theirConfirmed = deal.my_party === "founder" ? s.investor_confirmed : s.founder_confirmed;
  const blocking = s.review_findings.some((f) => f.blocking);
  const pending = s.review_status === "pending";
  const done = s.status === "confirmed";
  const error = [confirm, changes].find((m) => m.isError)?.error;

  return (
    <div className="flex flex-col gap-gutter-md">
      <div className="flex flex-wrap items-center gap-gutter-sm">
        <h3 className="font-title text-title-md">Deal summary, version {s.version}</h3>
        <span
          className={cn(
            "rounded-full px-2.5 py-0.5 font-label text-label-sm",
            done
              ? "bg-success-container text-on-success-container"
              : s.status === "superseded"
                ? "bg-surface-muted text-on-surface-muted"
                : "bg-warning-container text-on-warning-container",
          )}
        >
          {done ? "Finalized by both" : s.status === "superseded" ? "Replaced by a newer version" : "Waiting for confirmations"}
        </span>
        {s.ai_generated && <AiGeneratedLabel />}
      </div>

      {s.ai_filled_keys.length > 0 && (
        <Alert tone="warning" title="Extracted from chat context">
          Review these terms extracted from your conversation before confirming: {s.ai_filled_keys.map(termLabel).join(", ")}.
        </Alert>
      )}
      {s.conflicts.length > 0 && (
        <Alert tone="warning" title="Discrepancies detected">
          {s.conflicts
            .map((c) => `${termLabel(c.term_key)}: agreed ${displayTerm(c.term_key, c.confirmed_value)}, mentioned ${displayTerm(c.term_key, c.extracted_value)}`)
            .join("; ")}
          .
        </Alert>
      )}

      <dl className="grid grid-cols-1 gap-x-gutter-lg sm:grid-cols-2">
        {Object.entries(s.terms).map(([key, value]) => (
          <div key={key} className="flex justify-between gap-gutter-sm border-b border-outline-variant py-1.5 text-body-sm tabular-nums">
            <dt className="text-on-surface-muted">{termLabel(key)}</dt>
            <dd className="text-right font-label">{displayTerm(key, value)}</dd>
          </div>
        ))}
      </dl>

      {s.fees && <FeeTable fees={s.fees} />}

      <div className="flex flex-col gap-gutter-xs">
        <h4 className="font-label text-label-lg">Final review</h4>
        {pending && <Loading label="The final review is running..." />}
        {s.review_status === "llm_unavailable" && (
          <Alert tone="info">The AI part of the review is unavailable. The rule-based checks below still apply.</Alert>
        )}
        {!pending && s.review_findings.length === 0 && <p className="text-body-sm text-on-surface-muted">No issues found.</p>}
        <Findings items={s.review_findings} />
      </div>

      <p className="text-body-sm text-on-surface-muted" role="status">
        You: {s.my_confirmed ? "confirmed" : "not confirmed"} · {deal.counterpart.full_name}: {theirConfirmed ? "confirmed" : "not confirmed"}
      </p>
      {error !== undefined && <Alert>{dealMessage(error)}</Alert>}

      {done ? (
        <div className="flex flex-wrap items-center justify-between gap-gutter-sm rounded-md border border-primary/30 bg-primary-container/30 p-gutter-md">
          <div>
            <p className="font-title text-title-md text-on-surface">Finalized deal summary ready</p>
            <p className="text-body-sm text-on-surface-muted">
              Both parties confirmed the deal summary. Continue to the Contracts section to review and sign.
            </p>
          </div>
          <Link
            to={deal.contract_id ? `/contracts/${deal.contract_id}` : "/contracts"}
            className="inline-flex min-h-10 items-center gap-1.5 rounded bg-primary px-gutter-md font-label text-label-md text-on-primary hover:bg-primary-hover"
          >
            {deal.contract_id ? "Move to contract" : "Go to Contracts"} <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </div>
      ) : s.status === "draft" && !s.my_confirmed ? (
        asking ? (
          <form
            className="flex flex-col gap-gutter-xs"
            onSubmit={(e) => {
              e.preventDefault();
              changes.mutate({ version: s.version, message: message.trim() }, { onSuccess: () => setAsking(false) });
            }}
          >
            <label htmlFor="changes-message" className="font-label text-label-md">
              What should change? (10 to 2000 characters)
            </label>
            <textarea
              id="changes-message"
              rows={3}
              value={message}
              maxLength={2000}
              onChange={(e) => setMessage(e.target.value)}
              className="rounded border border-outline-variant bg-surface-card p-gutter-sm text-body-sm"
            />
            <div className="flex gap-gutter-sm">
              <Button type="submit" className="w-auto" disabled={message.trim().length < 10} loading={changes.isPending} loadingLabel="Sending...">
                Send request
              </Button>
              <Button variant="secondary" className="w-auto" onClick={() => setAsking(false)}>
                Cancel
              </Button>
            </div>
          </form>
        ) : (
          <div className="flex flex-wrap gap-gutter-sm">
            <Button className="w-auto" disabled={pending || blocking} loading={confirm.isPending} loadingLabel="Confirming..." onClick={() => confirm.mutate(s.version)}>
              Confirm final terms
            </Button>
            <Button variant="secondary" className="w-auto" onClick={() => setAsking(true)}>
              Request changes
            </Button>
          </div>
        )
      ) : null}
    </div>
  );
}

/** Term sheet and deal summary generated from the negotiation chat context, transitioning to Contracts once finalized. */
export function SummaryPanel({ deal }: { deal: DealDetail }) {
  const sheet = useTermSheet(deal.id);
  const summary = useSummary(deal.id, deal.has_summary);
  const create = useCreateSummary(deal.id);
  const [showSheet, setShowSheet] = useState(false);
  const live = deal.status === "open" || deal.status === "summary_pending";

  return (
    <section
      className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-md shadow-card"
      aria-label="Term sheet and summary"
    >
      <div className="flex flex-wrap items-center justify-between gap-gutter-sm border-b border-outline-variant pb-gutter-sm">
        <div>
          <h2 className="flex items-center gap-2 font-title text-title-md">
            <FileCheck2 className="h-5 w-5 text-primary" aria-hidden="true" /> Term sheet &amp; deal summary
          </h2>
          <p className="text-body-sm text-on-surface-muted">
            Generated from your negotiation chat and accepted offer. Once confirmed by both parties, the deal moves to Contracts.
          </p>
        </div>
        {sheet.data && sheet.data.sections.length > 0 && (
          <div className="flex items-center gap-gutter-sm">
            <div
              className="h-2 w-36 overflow-hidden rounded-full bg-surface-muted"
              role="progressbar"
              aria-valuenow={sheet.data.completeness_pct}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-label="Term sheet completeness"
            >
              <div className="h-full bg-electric-blue" style={{ width: `${sheet.data.completeness_pct}%` }} />
            </div>
            <span className="font-label text-label-sm tabular-nums text-on-surface-muted">{sheet.data.completeness_pct}%</span>
          </div>
        )}
      </div>

      {sheet.isError && <Alert>{dealMessage(sheet.error)}</Alert>}
      {sheet.data && sheet.data.sections.length > 0 && (
        <div>
          <button
            type="button"
            onClick={() => setShowSheet((v) => !v)}
            aria-expanded={showSheet}
            className="inline-flex items-center gap-1 font-label text-label-md text-primary hover:underline"
          >
            <ChevronDown className={cn("h-4 w-4 transition-transform", showSheet && "rotate-180")} aria-hidden="true" />
            {showSheet ? "Hide" : "Show"} generated term sheet
          </button>
          {showSheet && (
            <div className="mt-gutter-sm grid grid-cols-1 gap-gutter-md md:grid-cols-2">
              {sheet.data.sections.map((sec) => (
                <div key={sec.title}>
                  <h3 className="mb-1 font-label text-label-lg">{sec.title}</h3>
                  <ul className="text-body-sm">
                    {sec.items.map((i) => (
                      <li key={i.key} className="flex justify-between gap-gutter-sm border-b border-outline-variant py-1">
                        <span className="flex items-center gap-1 text-on-surface-muted">
                          {i.state === "confirmed" && <CheckCircle2 className="h-3.5 w-3.5 text-success" aria-label="Confirmed" />}
                          {i.label}
                          {i.required && <span className="text-error" aria-label="required">*</span>}
                        </span>
                        <span className="text-right tabular-nums">{i.value_display || "Not set"}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {summary.isPending && summary.fetchStatus !== "idle" ? (
        <Loading label="Loading summary..." />
      ) : summary.isError ? (
        <Alert>{dealMessage(summary.error)}</Alert>
      ) : summary.data ? (
        <SummaryView key={summary.data.version} deal={deal} s={summary.data} />
      ) : live ? (
        <div className="flex flex-wrap items-center justify-between gap-gutter-sm rounded-md bg-surface p-gutter-md">
          <div className="flex flex-col gap-1">
            <p className="font-label text-label-lg text-on-surface">Ready to generate your term sheet &amp; summary?</p>
            <p className="text-body-sm text-on-surface-muted">
              CrowdRaise drafts the term sheet and summary from your chat context and offer terms for both parties to confirm.
            </p>
            {create.isError && <Alert>{dealMessage(create.error)}</Alert>}
          </div>
          <Button className="w-auto shrink-0" loading={create.isPending} loadingLabel="Generating summary..." onClick={() => create.mutate()}>
            <span className="inline-flex items-center gap-2 whitespace-nowrap">
              <Sparkles className="h-4 w-4" aria-hidden="true" /> Generate term sheet &amp; summary
            </span>
          </Button>
        </div>
      ) : deal.contract_id ? (
        <div className="flex flex-wrap items-center justify-between gap-gutter-sm rounded-md border border-primary/30 bg-primary-container/30 p-gutter-md">
          <p className="text-body-sm text-on-surface">This deal has been finalized and moved to Contracts.</p>
          <Link
            to={`/contracts/${deal.contract_id}`}
            className="inline-flex min-h-10 items-center gap-1.5 rounded bg-primary px-gutter-md font-label text-label-md text-on-primary hover:bg-primary-hover"
          >
            Open contract <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </div>
      ) : (
        <p className="text-body-sm text-on-surface-muted">There is no summary for this deal.</p>
      )}
    </section>
  );
}
