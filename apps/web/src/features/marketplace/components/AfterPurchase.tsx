import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { dollarsExact } from "@/features/dashboards/format";
import { formatDate } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { TextArea } from "@/features/startups/components/StartupFields";
import { LIMITS } from "../constants";
import { marketMessage } from "../errors";
import { useDispute, useDownload, useRefund, useReviews, useSaveReview } from "../hooks";
import type { PurchaseDetail, Review } from "../types";
import { Panel } from "./Bits";
import { ReasonForm } from "./ReasonForm";

export function DownloadPanel({ purchase: p }: { purchase: PurchaseDetail }) {
  const download = useDownload(p.id);
  const newer = p.latest_version !== null && p.latest_version > p.version;
  const go = (latest: boolean) => download.mutate(latest, { onSuccess: (file) => window.location.assign(file.url) });
  return (
    <Panel title="Download">
      {!p.first_downloaded_at && p.charged && <p className="text-body-sm text-on-surface-muted">After you download it, this agent can&rsquo;t be refunded any more.</p>}
      {download.isError && <Alert>{marketMessage(download.error)}</Alert>}
      <div className="flex flex-wrap gap-gutter-sm">
        <Button className="w-auto" loading={download.isPending} loadingLabel="Preparing..." onClick={() => go(newer)}>Download version {newer ? p.latest_version : p.version}</Button>
        {newer && <Button variant="secondary" className="w-auto" disabled={download.isPending} onClick={() => go(false)}>Version {p.version}, the one you got</Button>}
      </div>
      {download.data && <p className="break-all text-body-sm text-on-surface-muted">{download.data.filename}, SHA-256: <code className="font-mono">{download.data.sha256}</code></p>}
    </Panel>
  );
}

function ReviewForm({ purchase, old }: { purchase: PurchaseDetail; old?: Review }) {
  const [rating, setRating] = useState(old?.rating ?? 0);
  const [text, setText] = useState(old?.text ?? "");
  const save = useSaveReview(purchase);
  return (
    <form
      className="flex flex-col gap-gutter-md"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate({ rating, text: text.trim() });
      }}
    >
      <fieldset>
        <legend className="font-label text-label-md">Your rating</legend>
        <div className="flex flex-wrap gap-gutter-sm pt-1">
          {[1, 2, 3, 4, 5].map((n) => (
            <label key={n} className="flex min-h-11 cursor-pointer items-center gap-1.5 rounded border border-outline-variant px-gutter-sm text-body-md has-[:checked]:border-primary has-[:checked]:bg-primary-container">
              <input type="radio" name="rating" value={n} checked={rating === n} onChange={() => setRating(n)} className="accent-primary" />
              {n} star{n === 1 ? "" : "s"}
            </label>
          ))}
        </div>
      </fieldset>
      <TextArea label="Your review (optional)" maxLength={LIMITS.review} value={text} onChange={(e) => setText(e.target.value)} />
      <p className="text-body-sm text-on-surface-muted">Everybody can read it, together with your name.</p>
      {save.isError && <Alert>{marketMessage(save.error)}</Alert>}
      {save.isSuccess && <Alert tone="success">Your review is saved.</Alert>}
      <Button type="submit" className="w-auto self-start" disabled={!rating} loading={save.isPending} loadingLabel="Saving...">{old ? "Save changes" : "Send review"}</Button>
    </form>
  );
}

/** Your own review is among the public ones. One that isn't there was hidden by a moderator and can't be changed. */
export function ReviewPanel({ purchase: p }: { purchase: PurchaseDetail }) {
  const list = useReviews(p.listing_id);
  const mine = list.data?.pages.flatMap((page) => page.results).find((r) => r.id === p.review_id);
  return (
    <Panel title={p.review_id ? "Your review" : "Review this agent"}>
      {!p.review_id ? <ReviewForm purchase={p} /> : list.isPending ? <Loading label="Loading your review..." /> : mine ? <ReviewForm key={mine.id} purchase={p} old={mine} /> : <p className="text-body-sm text-on-surface-muted">You reviewed this agent. {list.hasNextPage ? <button type="button" className="font-label text-primary underline" onClick={() => void list.fetchNextPage()}>Look for it in older reviews</button> : "It can't be changed right now."}</p>}
    </Panel>
  );
}

const DISPUTE_DAYS = 14; // `dispute_window_days`; the server has the last word

export function ProblemPanel({ purchase: p }: { purchase: PurchaseDetail }) {
  const [open, setOpen] = useState<"refund" | "dispute" | null>(null);
  const refund = useRefund(p.id);
  const dispute = useDispute(p.id);
  if (p.refund)
    return (
      <Panel title="Refund">
        <p className="text-body-md">{p.refund.status === "pending" ? `Your refund of ${dollarsExact(p.refund.amount_minor)} is being processed.` : p.refund.amount_minor ? `${dollarsExact(p.refund.amount_minor)} was refunded${p.refund.completed_at ? ` on ${formatDate(p.refund.completed_at)}` : ""}.` : "You returned this agent."} You no longer have access.</p>
      </Panel>
    );
  if (p.open_dispute_id) return <Panel title="Dispute"><p className="text-body-md">Your dispute is open. CrowdRaise looks at it and tells you the result.</p></Panel>;
  if (!p.has_access || !p.paid_at) return null;
  const canReturn = Boolean(p.refundable_until && new Date(p.refundable_until) > new Date() && p.status === "paid");
  const canDispute = new Date(p.paid_at).getTime() + DISPUTE_DAYS * 86_400_000 > Date.now();
  if (!canReturn && !canDispute) return null;
  return (
    <Panel title="Something wrong?">
      {open === "refund" ? (
        <ReasonForm label="Why are you returning it?" note={p.amount_minor ? `You get ${dollarsExact(p.amount_minor)} back and lose access to this agent at once.` : "You lose access to this agent at once."} button="Return this agent" min={1} max={500} mutation={refund} onCancel={() => setOpen(null)} />
      ) : open === "dispute" ? (
        <ReasonForm label="What went wrong?" note="CrowdRaise reviews the purchase. The seller sees what you write. The seller's share is kept back until it is decided." button="Open a dispute" min={LIMITS.disputeMin} max={2000} mutation={dispute} onCancel={() => setOpen(null)} />
      ) : (
        <div className="flex flex-wrap gap-gutter-sm">
          {canReturn && <Button variant="secondary" className="w-auto" onClick={() => setOpen("refund")}>Return this agent</Button>}
          {canDispute && <Button variant="secondary" className="w-auto" onClick={() => setOpen("dispute")}>Report a problem</Button>}
          {canReturn && p.refundable_until && <p className="w-full text-body-sm text-on-surface-muted">You can return it until {formatDate(p.refundable_until)}, as long as you haven&rsquo;t used it.</p>}
        </div>
      )}
    </Panel>
  );
}
