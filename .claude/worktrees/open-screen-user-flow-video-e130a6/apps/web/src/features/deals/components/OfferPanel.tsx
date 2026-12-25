import { ArrowRight, Calculator, Check, CheckCircle2, Clock, RefreshCw, X, XCircle } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { formatWhen } from "@/features/platform/format";
import { formatUsd } from "@/features/startups/money";
import { cn } from "@/lib/cn";
import { dealMessage } from "../errors";
import { useFinalizeDeal, useOffers, useRespondOffer, useSubmitOffer, useSummary } from "../hooks";
import type { DealDetail, DealOffer, OfferStatus } from "../types";

/** Equity (%) = (Investor's Offer / Founder's Funding Ask) * Originally Offered Equity (%) */
export function calculateProportionalEquity(
  offerDollars: number,
  fundingAskMinor: number | null | undefined,
  equityOfferedPct: string | null | undefined,
): string | null {
  if (!Number.isFinite(offerDollars) || offerDollars <= 0) return null;
  if (!fundingAskMinor || fundingAskMinor <= 0 || !equityOfferedPct) return null;
  const askDollars = fundingAskMinor / 100;
  const offered = Number.parseFloat(equityOfferedPct);
  if (!Number.isFinite(offered) || offered <= 0) return null;
  const raw = (offerDollars / askDollars) * offered;
  const clamped = Math.min(Math.max(raw, 0.0001), 100);
  return Number(clamped.toFixed(4)).toString();
}

const OFFER_STATUS_STYLE: Record<OfferStatus, { label: string; cls: string }> = {
  pending: { label: "Pending response", cls: "bg-warning-container text-on-warning-container" },
  accepted: { label: "Accepted", cls: "bg-success-container text-on-success-container" },
  rejected: { label: "Rejected", cls: "bg-error-container text-on-error-container" },
  countered: { label: "Countered", cls: "bg-surface-muted text-on-surface-muted" },
  superseded: { label: "Superseded", cls: "bg-surface-muted text-on-surface-muted" },
};

function OfferStatusPill({ status }: { status: OfferStatus }) {
  const s = OFFER_STATUS_STYLE[status] ?? OFFER_STATUS_STYLE.pending;
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 font-label text-label-sm", s.cls)}>
      {status === "accepted" && <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />}
      {status === "rejected" && <XCircle className="h-3.5 w-3.5" aria-hidden="true" />}
      {status === "pending" && <Clock className="h-3.5 w-3.5" aria-hidden="true" />}
      {status === "countered" && <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />}
      {s.label}
    </span>
  );
}

export function OfferForm({
  fundingAskMinor,
  equityOfferedPct,
  initialDollars = "",
  initialEquity = "",
  submitLabel,
  loading,
  error,
  onSubmit,
  onCancel,
}: {
  fundingAskMinor: number | null | undefined;
  equityOfferedPct: string | null | undefined;
  initialDollars?: string;
  initialEquity?: string;
  submitLabel: string;
  loading: boolean;
  error: unknown;
  onSubmit: (v: { investment_amount_minor: number; equity_pct: string | null; note: string }) => void;
  onCancel?: () => void;
}) {
  const [amountInput, setAmountInput] = useState(initialDollars);
  const [customEquity, setCustomEquity] = useState(Boolean(initialEquity));
  const [equityInput, setEquityInput] = useState(initialEquity);
  const [note, setNote] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);

  const parsedDollars = Number.parseFloat(amountInput.replace(/,/g, "").trim());
  const autoEquity = calculateProportionalEquity(parsedDollars, fundingAskMinor, equityOfferedPct);
  const effectiveEquity = customEquity ? equityInput.trim() : (autoEquity ?? equityInput.trim());

  return (
    <form
      className="flex flex-col gap-gutter-sm rounded border border-outline-variant bg-surface p-gutter-md"
      onSubmit={(e) => {
        e.preventDefault();
        setLocalError(null);
        if (!Number.isFinite(parsedDollars) || parsedDollars < 1) {
          setLocalError("Enter an investment amount of at least $1.00.");
          return;
        }
        const eqNum = Number.parseFloat(effectiveEquity);
        if (!Number.isFinite(eqNum) || eqNum <= 0 || eqNum > 100) {
          setLocalError("Equity percentage must be greater than 0% and at most 100%.");
          return;
        }
        onSubmit({
          investment_amount_minor: Math.round(parsedDollars * 100),
          equity_pct: customEquity || !autoEquity ? effectiveEquity : null,
          note: note.trim(),
        });
      }}
    >
      <div className="grid grid-cols-1 gap-gutter-sm sm:grid-cols-2">
        <label className="flex flex-col gap-1">
          <span className="font-label text-label-md">Investment amount (USD)</span>
          <input
            type="number"
            min="1"
            step="any"
            inputMode="decimal"
            placeholder={fundingAskMinor ? String(Math.max(100, Math.round(fundingAskMinor / 100 / 10))) : "500"}
            value={amountInput}
            onChange={(e) => setAmountInput(e.target.value)}
            className="min-h-10 rounded border border-outline-variant bg-surface-card px-3 text-body-md tabular-nums"
            required
          />
          {fundingAskMinor ? (
            <span className="text-body-sm text-on-surface-muted tabular-nums">
              You may invest less than the {formatUsd(fundingAskMinor)} ask.
            </span>
          ) : null}
        </label>

        <div className="flex flex-col gap-1">
          <div className="flex items-center justify-between gap-2">
            <span className="font-label text-label-md">Proposed equity (%)</span>
            {autoEquity && (
              <label className="inline-flex cursor-pointer items-center gap-1.5 font-label text-label-sm text-primary">
                <input
                  type="checkbox"
                  checked={customEquity}
                  onChange={(e) => {
                    setCustomEquity(e.target.checked);
                    if (e.target.checked && !equityInput) setEquityInput(autoEquity);
                  }}
                />
                Customize equity
              </label>
            )}
          </div>
          {customEquity || !autoEquity ? (
            <input
              type="number"
              min="0.0001"
              max="100"
              step="any"
              inputMode="decimal"
              placeholder={autoEquity ?? "0.1"}
              value={equityInput}
              onChange={(e) => setEquityInput(e.target.value)}
              className="min-h-10 rounded border border-outline-variant bg-surface-card px-3 text-body-md tabular-nums"
              required
            />
          ) : (
            <div
              className="flex min-h-10 items-center justify-between rounded border border-secondary/40 bg-secondary-container/30 px-3 font-mono text-mono-md tabular-nums"
              data-testid="auto-calculated-equity"
            >
              <span>{autoEquity}%</span>
              <span className="inline-flex items-center gap-1 font-label text-label-sm text-secondary">
                <Calculator className="h-3.5 w-3.5" aria-hidden="true" /> Auto-calculated
              </span>
            </div>
          )}
          {autoEquity && (
            <span className="text-body-sm text-on-surface-muted tabular-nums">
              Proportional baseline: {autoEquity}% ({formatUsd(Math.round(parsedDollars * 100))} / {formatUsd(fundingAskMinor)} × {equityOfferedPct}%)
            </span>
          )}
        </div>
      </div>

      <label className="flex flex-col gap-1">
        <span className="font-label text-label-md">Conditions or note (optional)</span>
        <input
          type="text"
          maxLength={1000}
          placeholder="e.g., Quarterly investor updates, pro-rata rights, milestone schedule"
          value={note}
          onChange={(e) => setNote(e.target.value)}
          className="min-h-10 rounded border border-outline-variant bg-surface-card px-3 text-body-sm"
        />
      </label>

      {localError && <Alert>{localError}</Alert>}
      {Boolean(error) && <Alert>{dealMessage(error)}</Alert>}

      <div className="flex flex-wrap gap-gutter-sm">
        <Button type="submit" className="w-auto" loading={loading} loadingLabel="Submitting...">
          {submitLabel}
        </Button>
        {onCancel && (
          <Button type="button" variant="secondary" className="w-auto" onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
}

export function OfferPanel({ deal }: { deal: DealDetail }) {
  const offersQ = useOffers(deal.id);
  const summaryQ = useSummary(deal.id, deal.has_summary);
  const submit = useSubmitOffer(deal.id);
  const respond = useRespondOffer(deal.id);
  const finalize = useFinalizeDeal(deal.id);

  const [showNewForm, setShowNewForm] = useState(false);
  const [counterOffer, setCounterOffer] = useState<DealOffer | null>(null);
  const [rejectingId, setRejectingId] = useState<string | null>(null);
  const [rejectReason, setRejectReason] = useState("");
  const [finalizedContractId, setFinalizedContractId] = useState<string | null>(deal.contract_id);

  const offers = offersQ.data?.offers ?? [];
  const startupTerms = offersQ.data?.startup_terms ?? {
    funding_ask_minor: deal.startup.funding_ask_minor ?? null,
    equity_offered_pct: deal.startup.equity_offered_pct ?? null,
    currency: deal.startup.currency ?? "USD",
  };
  const locked = offersQ.data?.locked ?? (deal.status !== "open" && deal.status !== "summary_pending");
  const activeOffer = offers[0] ?? null;
  const pendingOffer = offers.find((o) => o.status === "pending") ?? null;
  const acceptedOffer = offers.find((o) => o.status === "accepted") ?? null;
  const canRespondPending = Boolean(pendingOffer && pendingOffer.proposed_by !== deal.my_party && !locked);
  const contractId = deal.contract_id ?? finalizedContractId;

  const summary = summaryQ.data;
  const founderConfirmed = Boolean(summary?.founder_confirmed) || deal.status === "agreed" || deal.status === "contracting" || deal.status === "contracted";
  const investorConfirmed = Boolean(summary?.investor_confirmed) || deal.status === "agreed" || deal.status === "contracting" || deal.status === "contracted";
  const myConfirmed = deal.my_party === "founder" ? founderConfirmed : investorConfirmed;

  const impliedVal =
    startupTerms.funding_ask_minor && startupTerms.equity_offered_pct && Number.parseFloat(startupTerms.equity_offered_pct) > 0
      ? Math.round((startupTerms.funding_ask_minor * 100) / Number.parseFloat(startupTerms.equity_offered_pct))
      : null;

  return (
    <section
      aria-label="Investment offer and deal finalization"
      className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-md shadow-card"
    >
      <div className="flex flex-wrap items-start justify-between gap-gutter-sm">
        <div>
          <h2 className="font-title text-title-md">Investment Offer &amp; Equity Calculator</h2>
          <p className="text-body-sm text-on-surface-muted">
            Propose any investment amount, calculate proportional equity automatically, negotiate terms, and mutually confirm to generate your contract.
          </p>
        </div>
        {!locked && !showNewForm && (
          <Button
            variant={offers.length === 0 ? "primary" : "secondary"}
            className="w-auto"
            onClick={() => {
              setCounterOffer(null);
              setRejectingId(null);
              setShowNewForm(true);
            }}
          >
            {offers.length === 0 ? "Send Offer" : "Send New Offer"}
          </Button>
        )}
      </div>

      <dl className="grid grid-cols-1 gap-gutter-sm rounded border border-outline-variant bg-surface-muted p-gutter-sm tabular-nums sm:grid-cols-3">
        <div>
          <dt className="font-label text-label-sm text-on-surface-muted">Founder&rsquo;s funding ask</dt>
          <dd className="font-title text-title-md">{formatUsd(startupTerms.funding_ask_minor)}</dd>
        </div>
        <div>
          <dt className="font-label text-label-sm text-on-surface-muted">Offered equity</dt>
          <dd className="font-title text-title-md">
            {startupTerms.equity_offered_pct ? `${startupTerms.equity_offered_pct}%` : "Not set"}
          </dd>
        </div>
        <div>
          <dt className="font-label text-label-sm text-on-surface-muted">Implied valuation</dt>
          <dd className="font-title text-title-md">{impliedVal ? formatUsd(impliedVal) : "—"}</dd>
        </div>
      </dl>

      {showNewForm && !locked && (
        <OfferForm
          fundingAskMinor={startupTerms.funding_ask_minor}
          equityOfferedPct={startupTerms.equity_offered_pct}
          submitLabel="Submit investment offer"
          loading={submit.isPending}
          error={submit.error}
          onSubmit={(vals) => submit.mutate(vals, { onSuccess: () => setShowNewForm(false) })}
          onCancel={() => setShowNewForm(false)}
        />
      )}

      {activeOffer && (
        <div className="flex flex-col gap-gutter-sm rounded border border-outline-variant bg-surface p-gutter-md">
          <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
            <div className="flex flex-wrap items-center gap-gutter-sm">
              <span className="font-title text-title-md tabular-nums">
                {formatUsd(activeOffer.investment_amount_minor)} for {activeOffer.equity_pct}% equity
              </span>
              <OfferStatusPill status={activeOffer.status} />
              <span className="rounded bg-surface-muted px-2 py-0.5 font-label text-label-sm text-on-surface-muted">
                {activeOffer.is_custom_equity ? "Custom equity" : "Auto-calculated equity"}
              </span>
            </div>
            <span className="text-body-sm text-on-surface-muted">
              Offer v{activeOffer.version} · proposed by <span className="capitalize">{activeOffer.proposed_by}</span> · {formatWhen(activeOffer.created_at)}
            </span>
          </div>

          {activeOffer.auto_calculated_equity_pct && activeOffer.is_custom_equity && (
            <p className="text-body-sm text-on-surface-muted tabular-nums">
              Proportional baseline for {formatUsd(activeOffer.investment_amount_minor)} would be {activeOffer.auto_calculated_equity_pct}% equity.
            </p>
          )}
          {activeOffer.note && <p className="text-body-sm text-on-surface">Note: {activeOffer.note}</p>}
          {activeOffer.status === "rejected" && activeOffer.rejection_reason && (
            <p className="text-body-sm text-error">Rejection reason: {activeOffer.rejection_reason}</p>
          )}

          {canRespondPending && pendingOffer && (
            <div className="flex flex-col gap-gutter-sm border-t border-outline-variant pt-gutter-sm">
              <div className="flex flex-wrap gap-gutter-sm">
                <Button
                  className="w-auto"
                  loading={respond.isPending}
                  loadingLabel="Accepting..."
                  onClick={() => respond.mutate({ offerId: pendingOffer.id, action: "accept" })}
                >
                  <Check className="h-4 w-4" aria-hidden="true" /> Accept offer
                </Button>
                <Button
                  variant="secondary"
                  className="w-auto"
                  disabled={respond.isPending}
                  onClick={() => {
                    setRejectingId(null);
                    setCounterOffer(counterOffer?.id === pendingOffer.id ? null : pendingOffer);
                  }}
                >
                  <RefreshCw className="h-4 w-4" aria-hidden="true" /> Counter offer
                </Button>
                <Button
                  variant="ghost"
                  className="w-auto text-error hover:bg-error-container"
                  disabled={respond.isPending}
                  onClick={() => {
                    setCounterOffer(null);
                    setRejectingId(rejectingId === pendingOffer.id ? null : pendingOffer.id);
                  }}
                >
                  <X className="h-4 w-4" aria-hidden="true" /> Reject offer
                </Button>
              </div>

              {respond.isError && !counterOffer && <Alert>{dealMessage(respond.error)}</Alert>}

              {counterOffer?.id === pendingOffer.id && (
                <OfferForm
                  fundingAskMinor={startupTerms.funding_ask_minor}
                  equityOfferedPct={startupTerms.equity_offered_pct}
                  initialDollars={String(pendingOffer.investment_amount_minor / 100)}
                  initialEquity={pendingOffer.equity_pct}
                  submitLabel="Send counter offer"
                  loading={respond.isPending}
                  error={respond.error}
                  onSubmit={(vals) =>
                    respond.mutate(
                      {
                        offerId: pendingOffer.id,
                        action: "counter",
                        investment_amount_minor: vals.investment_amount_minor,
                        equity_pct: vals.equity_pct,
                        note: vals.note,
                      },
                      { onSuccess: () => setCounterOffer(null) },
                    )
                  }
                  onCancel={() => setCounterOffer(null)}
                />
              )}

              {rejectingId === pendingOffer.id && (
                <form
                  className="flex flex-col gap-gutter-sm rounded border border-error/30 bg-error-container/30 p-gutter-sm"
                  onSubmit={(e) => {
                    e.preventDefault();
                    respond.mutate(
                      { offerId: pendingOffer.id, action: "reject", rejection_reason: rejectReason.trim() },
                      {
                        onSuccess: () => {
                          setRejectingId(null);
                          setRejectReason("");
                        },
                      },
                    );
                  }}
                >
                  <label className="flex flex-col gap-1">
                    <span className="font-label text-label-md">Reason for rejecting (optional)</span>
                    <input
                      type="text"
                      maxLength={500}
                      value={rejectReason}
                      onChange={(e) => setRejectReason(e.target.value)}
                      placeholder="Explain what terms need to change"
                      className="min-h-10 rounded border border-outline-variant bg-surface-card px-3 text-body-sm"
                    />
                  </label>
                  <div className="flex gap-gutter-sm">
                    <Button type="submit" className="w-auto bg-error text-on-error hover:bg-error" loading={respond.isPending}>
                      Confirm rejection
                    </Button>
                    <Button type="button" variant="secondary" className="w-auto" onClick={() => setRejectingId(null)}>
                      Cancel
                    </Button>
                  </div>
                </form>
              )}
            </div>
          )}

          {pendingOffer && pendingOffer.proposed_by === deal.my_party && !locked && (
            <p className="text-body-sm text-on-surface-muted">
              Waiting for {deal.counterpart.full_name} to accept, counter, or reject this offer.
            </p>
          )}
        </div>
      )}

      {(acceptedOffer || contractId) && (
        <div className="flex flex-col gap-gutter-sm rounded border border-primary/30 bg-primary-container/30 p-gutter-md">
          <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
            <div>
              <h3 className="font-title text-title-sm text-on-surface">
                {contractId ? "Deal Finalized — Contract Created" : "Confirm & Finalize Deal"}
              </h3>
              <p className="text-body-sm text-on-surface-muted tabular-nums">
                {acceptedOffer
                  ? `Agreed terms: ${formatUsd(acceptedOffer.investment_amount_minor)} for ${acceptedOffer.equity_pct}% equity.`
                  : "Both parties have agreed on the investment terms."}
                {" "}Mutual confirmation transitions this deal to Contracts and auto-generates a draft agreement.
              </p>
            </div>
            {contractId ? (
              <Link
                to={`/contracts/${contractId}`}
                className="inline-flex min-h-10 items-center gap-1.5 rounded bg-primary px-gutter-md font-label text-label-md text-on-primary hover:bg-primary-hover"
              >
                Open Contract Draft <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            ) : (
              <Button
                className="w-auto"
                disabled={myConfirmed || finalize.isPending}
                loading={finalize.isPending}
                loadingLabel="Finalizing..."
                onClick={() =>
                  finalize.mutate(undefined, {
                    onSuccess: (res) => {
                      if (res.contract_id) setFinalizedContractId(res.contract_id);
                    },
                  })
                }
              >
                {myConfirmed ? "Waiting for counterparty confirmation..." : "Confirm & Finalize Deal"}
              </Button>
            )}
          </div>
          <div className="flex flex-wrap gap-gutter-md font-label text-label-sm">
            <span className={founderConfirmed ? "text-success" : "text-on-surface-muted"}>
              {founderConfirmed ? "✓ Founder confirmed" : "○ Founder confirmation pending"}
            </span>
            <span className={investorConfirmed ? "text-success" : "text-on-surface-muted"}>
              {investorConfirmed ? "✓ Investor confirmed" : "○ Investor confirmation pending"}
            </span>
          </div>
          {finalize.isError && <Alert>{dealMessage(finalize.error)}</Alert>}
        </div>
      )}

      {offers.length > 1 && (
        <details className="rounded border border-outline-variant bg-surface p-gutter-sm">
          <summary className="cursor-pointer font-label text-label-md text-on-surface-muted">
            Offer history ({offers.length} versions)
          </summary>
          <ul className="mt-2 divide-y divide-outline-variant text-body-sm tabular-nums">
            {offers.map((o) => (
              <li key={o.id} className="flex flex-wrap items-center justify-between gap-2 py-1.5">
                <span>
                  v{o.version} · <strong className="capitalize">{o.proposed_by}</strong>: {formatUsd(o.investment_amount_minor)} for {o.equity_pct}% equity
                  {o.is_custom_equity ? " (custom)" : " (auto)"}
                </span>
                <OfferStatusPill status={o.status} />
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
