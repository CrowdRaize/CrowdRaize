import { Link } from "react-router";
import { dollarsExact } from "@/features/dashboards/format";
import { Loading } from "@/features/startups/components/LoadState";
import { STATUS_LABEL, STATUS_TONE } from "../constants";
import { useSellerListings } from "../hooks";
import { Badge, DidNotLoad, LoadMore, Rating } from "./Bits";

/** My listings, each with what it needs from me. Used on the engineer's home and on the listings page. */
export function SellerListings() {
  const list = useSellerListings();
  const rows = list.data?.pages.flatMap((p) => p.results) ?? [];
  if (list.isPending) return <Loading label="Loading your agents..." />;
  if (list.isError && !list.data) return <DidNotLoad error={list.error} onRetry={list.refetch} />;
  if (rows.length === 0) return <p className="text-body-sm text-on-surface-muted">No agents yet. Create one, try its form, and send it to review when it is ready.</p>;
  return (
    <>
      <ul className="divide-y divide-outline-variant">
        {rows.map((l) => (
          <li key={l.id} className="flex flex-wrap items-center justify-between gap-gutter-sm py-gutter-sm">
            <div className="min-w-0">
              <Link to={`/seller/listings/${l.id}`} className="break-words font-label text-label-lg text-primary hover:underline">{l.title}</Link>
              <p className="flex flex-wrap gap-x-gutter-sm text-body-sm text-on-surface-muted">
                <span>{l.price_minor ? dollarsExact(l.price_minor) : "Free"}</span>
                {l.delivery === "hosted" && <span>{l.run_count.toLocaleString("en-US")} run{l.run_count === 1 ? "" : "s"}</span>}
                {l.published_version && <Rating avg={l.rating_avg} count={l.rating_count} />}
              </p>
              {l.review_reason && ["rejected", "suspended"].includes(l.status) && <p className="max-w-[64ch] break-words text-body-sm">{l.review_reason}</p>}
            </div>
            <Badge tone={STATUS_TONE[l.status]}>{STATUS_LABEL[l.status]}</Badge>
          </li>
        ))}
      </ul>
      <LoadMore query={list} />
    </>
  );
}
