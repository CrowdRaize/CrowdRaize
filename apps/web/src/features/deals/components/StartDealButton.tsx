import { Handshake, MessageSquare, X } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { formatUsd } from "@/features/startups/money";
import { dealMessage } from "../errors";
import { useCreateDeal, useSendDirectOffer } from "../hooks";
import { OfferForm } from "./OfferPanel";

type StartDealButtonProps = {
  startupId: string;
  startupName?: string;
  fundingAskMinor?: number | null;
  equityOfferedPct?: string | null;
};

/** Investor entry points on a published pitch: Start Chat (opens deal room) and Send Offer (direct offer to founder's Deals). */
export function StartDealButton({ startupId, startupName, fundingAskMinor, equityOfferedPct }: StartDealButtonProps) {
  const nav = useNavigate();
  const create = useCreateDeal();
  const sendOffer = useSendDirectOffer(startupId);
  const [offerOpen, setOfferOpen] = useState(false);
  const [sentDealId, setSentDealId] = useState<string | null>(null);

  const impliedVal =
    fundingAskMinor && equityOfferedPct && Number.parseFloat(equityOfferedPct) > 0
      ? Math.round((fundingAskMinor * 100) / Number.parseFloat(equityOfferedPct))
      : null;

  return (
    <div className="flex flex-col items-start gap-gutter-xs sm:items-end">
      <div className="flex flex-wrap items-center gap-gutter-sm">
        <Button
          className="w-auto"
          loading={create.isPending}
          loadingLabel="Opening chat..."
          onClick={() => create.mutate(startupId, { onSuccess: (d) => nav(`/deals/${d.id}`) })}
        >
          <span className="inline-flex items-center gap-2 whitespace-nowrap">
            <MessageSquare className="h-4 w-4 shrink-0" aria-hidden="true" /> Start Chat
          </span>
        </Button>
        <Button
          variant="secondary"
          className="w-auto"
          onClick={() => {
            setSentDealId(null);
            sendOffer.reset();
            setOfferOpen(true);
          }}
        >
          <span className="inline-flex items-center gap-2 whitespace-nowrap">
            <Handshake className="h-4 w-4 shrink-0" aria-hidden="true" /> Send Offer
          </span>
        </Button>
      </div>

      {create.isError && <Alert>{dealMessage(create.error)}</Alert>}

      {sentDealId && (
        <Alert tone="success" title="Offer sent">
          Your offer has been sent to the founder&rsquo;s Deals section.{" "}
          <Link to={`/deals/${sentDealId}`} className="font-label text-label-md text-primary hover:underline">
            Open deal room →
          </Link>
        </Alert>
      )}

      {offerOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="send-offer-dialog-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-deep-navy/40 p-gutter-md text-left"
          onClick={(e) => {
            if (e.target === e.currentTarget && !sendOffer.isPending) setOfferOpen(false);
          }}
        >
          <div className="flex max-h-[90vh] w-full max-w-[580px] flex-col gap-gutter-md overflow-y-auto rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-lg">
            <div className="flex items-start justify-between gap-gutter-sm">
              <div>
                <h2 id="send-offer-dialog-title" className="font-headline text-headline-sm">
                  Send Offer{startupName ? ` · ${startupName}` : ""}
                </h2>
                <p className="text-body-sm text-on-surface-muted">
                  Enter your investment amount. If it is lower than the ask, equity is calculated proportionally and sent to the founder&rsquo;s Deals section.
                </p>
              </div>
              <button
                type="button"
                aria-label="Close Send Offer dialog"
                disabled={sendOffer.isPending}
                onClick={() => setOfferOpen(false)}
                className="rounded p-1 text-on-surface-muted hover:bg-surface-muted hover:text-on-surface"
              >
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>

            <dl className="grid grid-cols-1 gap-gutter-sm rounded border border-outline-variant bg-surface-muted p-gutter-sm tabular-nums sm:grid-cols-3">
              <div>
                <dt className="font-label text-label-sm text-on-surface-muted">Funding ask</dt>
                <dd className="font-title text-title-md">{formatUsd(fundingAskMinor)}</dd>
              </div>
              <div>
                <dt className="font-label text-label-sm text-on-surface-muted">Offered equity</dt>
                <dd className="font-title text-title-md">{equityOfferedPct ? `${equityOfferedPct}%` : "Not set"}</dd>
              </div>
              <div>
                <dt className="font-label text-label-sm text-on-surface-muted">Implied valuation</dt>
                <dd className="font-title text-title-md">{impliedVal ? formatUsd(impliedVal) : "—"}</dd>
              </div>
            </dl>

            <OfferForm
              fundingAskMinor={fundingAskMinor}
              equityOfferedPct={equityOfferedPct}
              submitLabel="Send Offer"
              loading={sendOffer.isPending}
              error={sendOffer.error}
              onSubmit={(vals) =>
                sendOffer.mutate(vals, {
                  onSuccess: ({ deal }) => {
                    setOfferOpen(false);
                    setSentDealId(deal.id);
                  },
                })
              }
              onCancel={() => setOfferOpen(false)}
            />
          </div>
        </div>
      )}
    </div>
  );
}
