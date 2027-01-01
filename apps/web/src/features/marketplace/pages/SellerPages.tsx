import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { dollarsExact } from "@/features/dashboards/format";
import { formatDate } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { Badge, DidNotLoad, PageTitle, Panel } from "../components/Bits";
import { ListingEditor } from "../components/ListingEditor";
import { SellerListings } from "../components/SellerListings";
import { STATUS_LABEL, STATUS_TONE } from "../constants";
import { marketMessage } from "../errors";
import { useEarnings, useListingAction, useSellerListing } from "../hooks";
import type { SellerListing } from "../types";

export const NewAgentLink = () => <Link to="/seller/listings/new" className="inline-flex min-h-11 items-center rounded bg-primary px-gutter-lg font-label text-label-lg text-on-primary hover:bg-primary-hover">New agent</Link>;

export function SellerListingsPage() {
  return (
    <div className="flex flex-col gap-gutter-lg">
      <PageTitle title="Agents I sell" sub="Every agent is reviewed by CrowdRaise before buyers can see it." aside={<NewAgentLink />} />
      <Panel title="Listings"><SellerListings /></Panel>
    </div>
  );
}

export function NewListingPage() {
  const navigate = useNavigate();
  return (
    <div className="flex flex-col gap-gutter-lg">
      <PageTitle title="New agent" sub="Save a draft any time. Nobody sees it until you send it to review and it is approved." />
      <ListingEditor onSaved={(l) => void navigate(`/seller/listings/${l.id}`, { replace: true })} />
    </div>
  );
}

const NEXT: Record<SellerListing["status"], string> = {
  draft: "Only you can see this. Send it to review when it is complete.",
  pending_review: "CrowdRaise is reviewing this. You can't change it until that is done.",
  published: "Buyers can get this agent. Your changes reach them after a new review.",
  rejected: "The review asked for changes. Make them and send it again.",
  suspended: "CrowdRaise took this agent off sale. Contact support if you think this is a mistake.",
  unpublished: "Nobody new can get this agent. People who have it keep it.",
};

function Actions({ listing: l, dirty }: { listing: SellerListing; dirty: boolean }) {
  const [confirm, setConfirm] = useState<"unpublish" | "delete" | null>(null);
  const action = useListingAction(l.id);
  const navigate = useNavigate();
  const canSubmit = ["draft", "rejected", "unpublished"].includes(l.status) || (l.status === "published" && l.has_unpublished_changes);
  return (
    <Panel title="Status" aside={<Badge tone={STATUS_TONE[l.status]}>{STATUS_LABEL[l.status]}</Badge>}>
      <p className="max-w-[64ch] text-body-md">{NEXT[l.status]}</p>
      {l.review_reason && <Alert tone="warning" title="From the review">{l.review_reason}</Alert>}
      {action.isError && <Alert>{marketMessage(action.error)}</Alert>}
      {confirm ? (
        <div className="flex flex-wrap items-center gap-gutter-sm">
          <p className="w-full text-body-md">{confirm === "delete" ? "Delete this draft? This can't be undone." : "Take this agent off sale? To sell it again it needs a new review."}</p>
          <Button className="w-auto" loading={action.isPending} loadingLabel="One moment..." onClick={() => action.mutate(confirm, { onSuccess: () => (confirm === "delete" ? void navigate("/seller/listings", { replace: true }) : setConfirm(null)) })}>{confirm === "delete" ? "Delete the draft" : "Take it off sale"}</Button>
          <Button variant="secondary" className="w-auto" onClick={() => setConfirm(null)}>Keep it</Button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-gutter-sm">
          {canSubmit && <Button className="w-auto" disabled={dirty} loading={action.isPending} loadingLabel="Sending..." onClick={() => action.mutate("submit")}>Send to review</Button>}
          {l.status === "published" && <Button variant="secondary" className="w-auto" disabled={dirty} onClick={() => setConfirm("unpublish")}>Take off sale</Button>}
          {l.status === "draft" && !l.published_version && <Button variant="secondary" className="w-auto" onClick={() => setConfirm("delete")}>Delete draft</Button>}
          {canSubmit && dirty && <p className="text-body-sm text-on-surface-muted">Save your changes first.</p>}
          {l.published_version && <Link to={`/marketplace/${l.id}`} className="font-label text-label-md text-primary hover:underline">See what buyers see →</Link>}
        </div>
      )}
    </Panel>
  );
}

export function SellerListingPage() {
  const { id = "" } = useParams();
  const listing = useSellerListing(id);
  const [dirty, setDirty] = useState(false);
  const l = listing.data;
  if (listing.isPending) return <Loading label="Loading the agent..." />;
  if (!l) return <DidNotLoad error={listing.error} onRetry={listing.refetch} />;
  return (
    <div className="flex flex-col gap-gutter-lg">
      <Link to="/seller/listings" className="w-fit font-label text-label-md text-primary hover:underline">← Agents I sell</Link>
      <PageTitle title={l.title} />
      <Actions listing={l} dirty={dirty} />
      <ListingEditor key={`${l.id}-${l.status}`} listing={l} onDirty={setDirty} onSaved={() => undefined} />
    </div>
  );
}

export function EarningsPage() {
  const earnings = useEarnings();
  const e = earnings.data;
  const total = e?.totals[0];
  return (
    <div className="flex flex-col gap-gutter-lg">
      <PageTitle title="Earnings" sub="What your agents earned, after the CrowdRaise fee." aside={<Link to="/settings/payouts" className="font-label text-label-lg text-primary hover:underline">Payout account →</Link>} />
      {earnings.isPending ? (
        <Loading label="Loading your earnings..." />
      ) : !e ? (
        <DidNotLoad error={earnings.error} onRetry={earnings.refetch} />
      ) : (
        <>
          <Panel title="Totals">
            <dl className="grid grid-cols-2 gap-gutter-md tabular-nums sm:grid-cols-4">
              {([["Earned", total?.net_minor], ["Paid out", total?.paid_out_minor], ["Ready for the next payout", total?.pending_minor], ["On hold", total?.held_minor]] as const).map(([label, value]) => (
                <div key={label}><dt className="text-body-sm text-on-surface-muted">{label}</dt><dd className="font-headline text-headline-sm">{dollarsExact(value ?? 0)}</dd></div>
              ))}
            </dl>
            <p className="text-body-sm text-on-surface-muted">The next payout is on {formatDate(e.next_payout_at)}. Less than {dollarsExact(e.min_payout_minor)} waits for a later week. New sales are on hold while buyers can still ask for a refund.</p>
          </Panel>
          <Panel title="By agent">
            {e.listings.length === 0 ? (
              <p className="text-body-sm text-on-surface-muted">Nothing sold yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[640px] text-left text-body-sm tabular-nums">
                  <thead className="border-b border-outline-variant text-on-surface-muted">
                    <tr>{["Agent", "Runs", "Sales", "Fee", "Refunded", "Earned"].map((h, i) => <th key={h} scope="col" className={`py-gutter-sm pr-gutter-md font-label ${i ? "text-right" : ""}`}>{h}</th>)}</tr>
                  </thead>
                  <tbody className="divide-y divide-outline-variant">
                    {e.listings.map((l) => (
                      <tr key={l.listing_id}>
                        <th scope="row" className="py-gutter-sm pr-gutter-md font-normal"><Link to={`/seller/listings/${l.listing_id}`} className="text-primary hover:underline">{l.title}</Link></th>
                        {[l.run_count.toLocaleString("en-US"), ...[l.gross_minor, l.fees_minor, l.refunded_minor, l.net_minor].map(dollarsExact)].map((v, i) => <td key={i} className="py-gutter-sm pr-gutter-md text-right">{v}</td>)}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </>
      )}
    </div>
  );
}
