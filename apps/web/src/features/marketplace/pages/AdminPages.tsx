import { useState } from "react";
import type { ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { dollarsExact } from "@/features/dashboards/format";
import { formatDate } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { SelectField } from "@/features/startups/components/StartupFields";
import { useAuthStore } from "@/stores/auth";
import { Badge, DidNotLoad, LoadMore, PageTitle, Panel } from "../components/Bits";
import { SchemaSummary } from "../components/Fields";
import { ReasonForm } from "../components/ReasonForm";
import { CATEGORY_LABEL, DECISIONS, DELIVERY_LABEL, LIMITS, STATUS_LABEL, STATUS_TONE, TOOL_LABEL } from "../constants";
import { useAdminDecision, useAdminListing, useQueue } from "../hooks";
import type { AdminDecision, AdminListing, ListingStatus } from "../types";

const useAllowed = () => {
  const admin = useAuthStore((s) => s.me?.admin);
  return Boolean(admin && (admin.is_super_admin || admin.permissions.includes("marketplace")));
};
const NotAllowed = () => <Alert tone="info" title="You don't have the marketplace permission">Ask a super admin if you need it.</Alert>;

const REVIEWABLE: ListingStatus[] = ["pending_review", "published", "suspended", "rejected", "unpublished"];

export function ReviewQueuePage() {
  const allowed = useAllowed();
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "pending_review";
  const list = useQueue(status, allowed);
  const rows = list.data?.pages.flatMap((p) => p.results) ?? [];
  if (!allowed) return <NotAllowed />;
  return (
    <div className="flex flex-col gap-gutter-lg">
      <PageTitle title="Agent reviews" sub="Oldest first." aside={<div className="w-56"><SelectField label="Show" options={REVIEWABLE.map((s) => [s, STATUS_LABEL[s]])} value={status} onChange={(e) => setParams({ status: e.target.value })} /></div>} />
      {list.isPending ? (
        <Loading label="Loading listings..." />
      ) : list.isError && !list.data ? (
        <DidNotLoad error={list.error} onRetry={list.refetch} />
      ) : rows.length === 0 ? (
        <p className="text-body-md text-on-surface-muted">{status === "pending_review" ? "Nothing is waiting for a review." : "No listings with this status."}</p>
      ) : (
        <ul className="divide-y divide-outline-variant rounded-md border border-outline-variant bg-surface-card">
          {rows.map((l) => (
            <li key={l.id} className="flex flex-wrap items-center justify-between gap-gutter-sm p-gutter-md">
              <div className="min-w-0">
                <Link to={`/admin/marketplace/listings/${l.id}`} className="break-words font-label text-label-lg text-primary hover:underline">{l.title}</Link>
                <p className="text-body-sm text-on-surface-muted">{l.seller.full_name} · {CATEGORY_LABEL[l.category]} · {DELIVERY_LABEL[l.delivery]}{l.submitted_at && ` · sent ${formatDate(l.submitted_at)}`}</p>
              </div>
              <Badge tone={STATUS_TONE[l.status]}>{l.published_version && l.status === "pending_review" ? "Change to an agent on sale" : STATUS_LABEL[l.status]}</Badge>
            </li>
          ))}
        </ul>
      )}
      <LoadMore query={list} />
    </div>
  );
}

const DECISION: Record<AdminDecision["decision"], { button: string; note: string; required: boolean }> = {
  approve: { button: "Approve", note: "Buyers can get this version right away.", required: false },
  reject: { button: "Ask for changes", note: "The seller reads your reason and can send it again.", required: true },
  suspend: { button: "Suspend", note: "It goes off sale and nobody can run it. The seller reads your reason.", required: true },
  reinstate: { button: "Put back on sale", note: "Buyers can get and run it again.", required: false },
};

/** One fact with the value buyers have now, when that is different. */
function Fact({ label, now, before }: { label: string; now: ReactNode; before?: ReactNode }) {
  return (
    <div>
      <dt className="font-label text-label-md text-on-surface-muted">{label}</dt>
      <dd className="whitespace-pre-wrap break-words text-body-md">{now}</dd>
      {before !== undefined && before !== now && <dd className="mt-1 whitespace-pre-wrap break-words border-l-2 border-warning pl-gutter-sm text-body-sm text-on-surface-muted">On sale now: {before || "nothing"}</dd>}
    </div>
  );
}

const json = (v: unknown) => JSON.stringify(v ?? null, null, 2);
const size = (bytes: number) => `${(bytes / 1048576).toFixed(1)} MB`;

function Facts({ l }: { l: AdminListing }) {
  const live = l.published_version;
  const old = live?.content as Partial<Record<"title" | "description", string>> & { hosted?: Record<string, unknown> | null } | undefined;
  return (
    <>
      <Panel title="Listing">
        <dl className="flex flex-col gap-gutter-md">
          <Fact label="Name" now={l.title} before={old?.title} />
          <Fact label="Description" now={l.description} before={old?.description} />
          <Fact label="Price" now={dollarsExact(l.price_minor)} before={live ? dollarsExact(live.price_minor) : undefined} />
          {l.delivery === "hosted" && <Fact label="Price per run" now={dollarsExact(l.per_run_fee_minor)} before={live ? dollarsExact(live.per_run_fee_minor) : undefined} />}
        </dl>
      </Panel>
      {l.hosted && (
        <Panel title="How it works">
          <dl className="flex flex-col gap-gutter-md">
            <Fact label="Instructions for the AI" now={l.hosted.system_prompt} before={old?.hosted?.system_prompt as string | undefined} />
            <Fact label="What it may do" now={l.hosted.tools.map((t) => TOOL_LABEL[t]).join(", ") || "Only answer"} before={Array.isArray(old?.hosted?.tools) ? (old.hosted.tools as (keyof typeof TOOL_LABEL)[]).map((t) => TOOL_LABEL[t]).join(", ") || "Only answer" : undefined} />
            <Fact label="Model and longest answer" now={`${l.hosted.model}, ${l.hosted.max_tokens_per_run} tokens`} />
          </dl>
        </Panel>
      )}
      {l.package && (
        <Panel title="Package">
          <dl className="flex flex-col gap-gutter-md">
            <Fact label="File" now={`${l.package.filename}, ${size(l.package.size_bytes)}`} />
            <Fact label="Security scan" now={l.package.scan_status} />
            <div><dt className="font-label text-label-md text-on-surface-muted">SHA-256</dt><dd className="break-all font-mono text-mono-md">{l.package.sha256}</dd></div>
          </dl>
          {live && live.package_document !== l.package.document && <Alert tone="warning">This is a different file from the one on sale.</Alert>}
        </Panel>
      )}
      {(["inputs_schema", "outputs_schema"] as const).map((key) => {
        const before = (live?.content as Record<string, unknown> | undefined)?.[key];
        const schema = l[key];
        return (
          <Panel key={key} title={key === "inputs_schema" ? "What buyers fill in" : "What they get back"}>
            {schema ? <SchemaSummary schema={schema} /> : <p>Nothing yet.</p>}
            {live && json(before) !== json(schema) && <p className="text-body-sm text-on-surface-muted">Changed since the version on sale.</p>}
            <details><summary className="w-fit cursor-pointer font-label text-label-md text-primary">JSON</summary><pre className="overflow-x-auto rounded bg-surface-muted p-gutter-md font-mono text-mono-md">{json(schema)}</pre></details>
          </Panel>
        );
      })}
      {l.sample_results.length > 0 && (
        <Panel title="Sample results">
          {l.sample_results.map((s, i) => <div key={i} className="rounded bg-surface-muted p-gutter-md text-body-md"><p className="whitespace-pre-wrap break-words">{s.text}</p>{s.image_document && <p className="text-body-sm text-on-surface-muted">With an image.</p>}</div>)}
        </Panel>
      )}
    </>
  );
}

export function ReviewListingPage() {
  const { id = "" } = useParams();
  const allowed = useAllowed();
  const listing = useAdminListing(id, allowed);
  const [open, setOpen] = useState<AdminDecision["decision"] | null>(null);
  const decide = useAdminDecision(id);
  const l = listing.data;
  if (!allowed) return <NotAllowed />;
  if (listing.isPending) return <Loading label="Loading the listing..." />;
  if (!l) return <DidNotLoad error={listing.error} onRetry={listing.refetch} />;
  return (
    <div className="flex flex-col gap-gutter-lg">
      <Link to="/admin/marketplace" className="w-fit font-label text-label-md text-primary hover:underline">← Agent reviews</Link>
      <PageTitle title={l.title} sub={`${l.seller.full_name} (${l.seller.status}) · ${CATEGORY_LABEL[l.category]} · ${DELIVERY_LABEL[l.delivery]}`} aside={<Badge tone={STATUS_TONE[l.status]}>{STATUS_LABEL[l.status]}</Badge>} />
      {l.review_reason && <Alert tone="info" title="Last reason">{l.review_reason}</Alert>}
      <Facts l={l} />
      {DECISIONS[l.status].length > 0 && (
        <Panel title="Decision">
          {open && DECISIONS[l.status].includes(open) ? (
            <ReasonForm
              key={open}
              label="Reason"
              note={DECISION[open].note}
              button={DECISION[open].button}
              min={LIMITS.reasonMin}
              max={2000}
              required={DECISION[open].required}
              mutation={{ mutate: (reason) => decide.mutate({ decision: open, reason, version: l.version }, { onSuccess: () => setOpen(null) }), isPending: decide.isPending, error: decide.error }}
              onCancel={() => {
                setOpen(null);
                decide.reset();
              }}
            />
          ) : (
            <div className="flex flex-wrap gap-gutter-sm">{DECISIONS[l.status].map((d, i) => <Button key={d} variant={i ? "secondary" : "primary"} className="w-auto" onClick={() => setOpen(d)}>{DECISION[d].button}</Button>)}</div>
          )}
        </Panel>
      )}
    </div>
  );
}
