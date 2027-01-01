import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { formatDate } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { SelectField } from "@/features/startups/components/StartupFields";
import { useStartups } from "@/features/startups/hooks";
import { useAuthStore } from "@/stores/auth";
import { Badge, DidNotLoad, LoadMore, PageTitle, Panel, Rating, Stars, perRun, priceText } from "../components/Bits";
import { SchemaSummary } from "../components/Fields";
import { BLOCKED_TEXT, CATEGORY_LABEL, DELIVERY_LABEL } from "../constants";
import { marketMessage } from "../errors";
import { useBuy, useListing, useReviews } from "../hooks";
import type { Listing } from "../types";

const OpenMine = ({ id }: { id: string }) => <Link to={`/marketplace/purchases/${id}`} className="font-label text-label-lg text-primary hover:underline">Open it in My agents →</Link>;

/** Only founders have startups to choose from; everybody else gets the agent for themselves. */
function StartupPicker({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const startups = useStartups();
  const rows = startups.data?.pages.flatMap((p) => p.results) ?? [];
  if (!rows.length) return null;
  return <SelectField label="Get it for" options={rows.map((s) => [s.id, s.name])} placeholder="Myself" value={value} onChange={(e) => onChange(e.target.value)} />;
}

function GetIt({ a }: { a: Listing }) {
  const role = useAuthStore((s) => s.me?.role);
  const navigate = useNavigate();
  const [startup, setStartup] = useState("");
  const buy = useBuy(a.id);
  const free = Boolean(a.display) || a.price_minor === 0;
  return (
    <Panel title={priceText(a)}>
      {!a.display && a.delivery === "hosted" && <p className="text-body-md">{perRun(a.per_run_fee_minor)}{a.per_run_fee_minor > 0 && ", paid from your credits. A failed run costs nothing."}</p>}
      <p className="text-body-sm text-on-surface-muted">{a.delivery === "hosted" ? "You fill in a form here and the agent does the work." : "You download the agent and run it yourself."}{!free && " You can return an agent you haven't used within 14 days."}</p>
      {a.viewer.can_buy ? (
        <>
          {a.viewer.purchase_id && <p className="text-body-sm">You already have this agent. You can also get it for another startup.</p>}
          {role === "founder" && <StartupPicker value={startup} onChange={setStartup} />}
          {buy.isError && <Alert>{marketMessage(buy.error)}</Alert>}
          <Button
            loading={buy.isPending || Boolean(buy.data?.checkout_url)}
            loadingLabel={free ? "Getting it..." : "Opening the payment page..."}
            onClick={() => buy.mutate(startup || null, { onSuccess: (r) => (r.checkout_url ? window.location.assign(r.checkout_url) : void navigate(`/marketplace/purchases/${r.purchase_id}`)) })}
          >
            {free ? "Get this agent" : "Buy this agent"}
          </Button>
        </>
      ) : (
        <p className="text-body-md">{a.viewer.reason && BLOCKED_TEXT[a.viewer.reason]}</p>
      )}
      {a.viewer.purchase_id && <OpenMine id={a.viewer.purchase_id} />}
    </Panel>
  );
}

function Reviews({ id }: { id: string }) {
  const list = useReviews(id);
  const rows = list.data?.pages.flatMap((p) => p.results) ?? [];
  return (
    <Panel title="Reviews">
      {list.isPending ? (
        <Loading label="Loading reviews..." />
      ) : list.isError && !list.data ? (
        <DidNotLoad error={list.error} onRetry={list.refetch} />
      ) : rows.length === 0 ? (
        <p className="text-body-sm text-on-surface-muted">No reviews yet. Buyers can write one after they used the agent.</p>
      ) : (
        <ul className="divide-y divide-outline-variant">
          {rows.map((r) => (
            <li key={r.id} className="flex flex-col gap-1 py-gutter-sm">
              <p className="flex flex-wrap items-center gap-gutter-sm text-body-sm"><Stars rating={r.rating} /><span className="font-label">{r.author}</span><span className="text-on-surface-muted">{formatDate(r.created_at)}{r.edited_at && ", edited"}</span></p>
              {r.text && <p className="whitespace-pre-wrap break-words text-body-md">{r.text}</p>}
            </li>
          ))}
        </ul>
      )}
      <LoadMore query={list} />
    </Panel>
  );
}

export function ListingPage() {
  const { id = "" } = useParams();
  const listing = useListing(id);
  const a = listing.data;
  if (listing.isPending) return <Loading label="Loading the agent..." />;
  if (!a) return <DidNotLoad error={listing.error} onRetry={listing.refetch} />;
  return (
    <div className="flex flex-col gap-gutter-lg">
      <Link to="/marketplace" className="w-fit font-label text-label-md text-primary hover:underline">← All agents</Link>
      <PageTitle title={a.title} sub={<>By {a.seller.name || "a CrowdRaise engineer"}{a.seller.headline && ` · ${a.seller.headline}`}</>} />
      <div className="flex flex-wrap items-center gap-gutter-sm">
        <Badge>{CATEGORY_LABEL[a.category]}</Badge>
        <Badge tone="bg-primary-container text-on-primary-container">{DELIVERY_LABEL[a.delivery]}</Badge>
        <Rating avg={a.rating_avg} count={a.rating_count} />
        <span className="text-body-sm text-on-surface-muted">Version {a.version}, {formatDate(a.published_at)}</span>
      </div>
      <div className="grid grid-cols-1 items-start gap-gutter-lg lg:grid-cols-[1fr_340px]">
        <div className="order-2 flex min-w-0 flex-col gap-gutter-lg lg:order-1">
          <Panel title="What it does"><p className="max-w-[72ch] whitespace-pre-wrap break-words text-body-md">{a.description}</p></Panel>
          {a.samples.length > 0 && (
            <Panel title="Sample results">
              {a.samples.map((s, i) => (
                <figure key={i} className="flex flex-col gap-gutter-sm rounded bg-surface-muted p-gutter-md">
                  {s.image_url && <img src={s.image_url} alt={`Sample result ${i + 1} of ${a.title}`} loading="lazy" className="max-h-96 w-fit max-w-full rounded" />}
                  {s.text && <p className="whitespace-pre-wrap break-words text-body-md">{s.text}</p>}
                </figure>
              ))}
            </Panel>
          )}
          <div className="grid grid-cols-1 gap-gutter-lg md:grid-cols-2">
            <Panel title="What you provide"><SchemaSummary schema={a.inputs_schema} /></Panel>
            <Panel title="What you get"><SchemaSummary schema={a.outputs_schema} /></Panel>
          </div>
          <Reviews id={a.id} />
        </div>
        <aside className="order-1 lg:sticky lg:top-gutter-lg lg:order-2"><GetIt a={a} /></aside>
      </div>
    </div>
  );
}
