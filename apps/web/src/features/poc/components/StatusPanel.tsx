import { ExternalLink, Rocket } from "lucide-react";
import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import { formatDate } from "@/features/platform/format";
import { CHECK_LABEL, CHECK_TONE, EDITABLE, STATUS_LABEL, STATUS_TONE } from "../constants";
import { issuesOf, pocMessage } from "../errors";
import { usePreviewLink, usePublish, useRestore, useRunCheck, useUnpublish } from "../hooks";
import type { PocSite } from "../types";

/** Where the demo stands, and the actions that move it: preview, check, publish, unpublish, restore. */
export function StatusPanel({ startupId, poc, owner }: { startupId: string; poc: PocSite; owner: boolean }) {
  const preview = usePreviewLink(poc.poc_id);
  const check = useRunCheck(poc.poc_id);
  const publish = usePublish(startupId, poc.poc_id);
  const unpublish = useUnpublish(startupId, poc.poc_id);
  const restore = useRestore(startupId, poc.poc_id);
  const [ack, setAck] = useState(false);
  const latest = poc.latest_version;
  const editable = EDITABLE.includes(poc.status);
  const alreadyLive = poc.status === "live" && poc.live_version === latest;
  const checks = check.data;
  const error = [preview, check, publish, unpublish, restore].find((m) => m.isError)?.error;

  return (
    <section aria-labelledby="h-status" className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg">
      <div className="flex flex-wrap items-start justify-between gap-gutter-sm">
        <div>
          <h2 id="h-status" className="font-headline text-headline-sm">Your demo</h2>
          <p className="text-body-sm text-on-surface-muted">
            {latest ? `Version ${latest} of ${poc.version_count}` : "No versions yet"}
            {poc.last_edited_at && ` · edited ${formatDate(poc.last_edited_at)}`}
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <span className={cn("rounded-full px-2.5 py-1 font-label text-label-sm", STATUS_TONE[poc.status])}>{STATUS_LABEL[poc.status]}</span>
          {poc.check_summary?.status && <span className={cn("rounded-full px-2.5 py-1 font-label text-label-sm", CHECK_TONE[poc.check_summary.status])}>{CHECK_LABEL[poc.check_summary.status]}</span>}
        </div>
      </div>

      {poc.ai_generated && <p className="text-body-sm text-on-surface-muted">AI-generated from your pitch. Review it before you publish.</p>}
      {poc.status === "taken_down" && <Alert title="This demo was taken down">{poc.takedown_reason ?? "CrowdRaise removed it. It cannot be changed or published."}</Alert>}
      {poc.status === "expired" && (
        <Alert tone="warning" title="This demo expired">
          Demos expire when they are not used for a while. {owner ? "The owner can restore it within 30 days." : "Ask the owner to restore it."}
        </Alert>
      )}
      {poc.status === "live" && poc.public_url && (
        <p className="text-body-md">Live at <a href={poc.public_url} target="_blank" rel="noopener noreferrer" className="font-label text-label-lg text-primary underline">{poc.public_url}</a>{poc.published_at && <span className="text-on-surface-muted"> · since {formatDate(poc.published_at)}</span>}</p>
      )}
      {poc.status === "live" && !alreadyLive && <Alert tone="info">Live is version {poc.live_version}. You have newer edits that visitors cannot see until you publish.</Alert>}
      {error !== undefined && (
        <Alert title={pocMessage(error)}>
          {issuesOf(error).length > 0 && <ul className="list-disc pl-5">{issuesOf(error).map((i) => <li key={i}>{i}</li>)}</ul>}
        </Alert>
      )}
      {checks && (
        <div className={cn("rounded border p-gutter-md", checks.status === "pass" ? "border-outline-variant bg-surface-muted" : checks.status === "soft_fail" ? "border-warning/30 bg-warning-container" : "border-error/30 bg-error-container")} role="status">
          <p className="font-label text-label-lg">Version {checks.version}: {CHECK_LABEL[checks.status]}</p>
          {checks.fix_before_publishing.length > 0 && <ul className="mt-1 list-disc pl-5 text-body-sm">{checks.fix_before_publishing.map((i, n) => <li key={n}>{i.message ?? i.code}</li>)}</ul>}
        </div>
      )}
      {preview.data && (
        <div className="flex flex-col gap-gutter-sm">
          <p className="text-body-sm">
            <a href={preview.data.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-label text-label-lg text-primary underline">Open the preview <ExternalLink className="h-4 w-4" aria-hidden="true" /></a>
            <span className="text-on-surface-muted"> · link expires {formatDate(preview.data.expires_at)}</span>
          </p>
        </div>
      )}

      {(preview.data?.url || (poc.status === "live" && poc.public_url)) && (
        <div className="flex flex-col gap-gutter-xs rounded border border-outline-variant bg-surface p-gutter-sm">
          <div className="flex flex-wrap items-center justify-between gap-gutter-xs px-1">
            <span className="font-label text-label-sm text-on-surface-muted">
              {preview.data?.url ? "Draft preview" : "Live preview"}
            </span>
            <a
              href={preview.data?.url ?? poc.public_url ?? "#"}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 font-label text-label-sm text-primary hover:underline"
            >
              Open in new tab <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
            </a>
          </div>
          <iframe
            key={preview.data?.url ?? poc.public_url ?? poc.poc_id}
            src={preview.data?.url ?? poc.public_url ?? undefined}
            title="Live demo preview"
            className="h-[560px] w-full rounded border border-outline-variant bg-surface-card"
            sandbox="allow-scripts allow-same-origin allow-forms allow-popups"
          />
        </div>
      )}

      {editable && latest && (
        <div className="flex flex-col gap-gutter-sm border-t border-outline-variant pt-gutter-md">
          <div className="flex flex-wrap gap-gutter-sm">
            <Button variant="secondary" className="w-auto" loading={preview.isPending} loadingLabel="Preparing..." onClick={() => preview.mutate(undefined)}>Preview latest</Button>
            {owner && <Button variant="secondary" className="w-auto" loading={check.isPending} loadingLabel="Checking..." onClick={() => check.mutate(latest)}>Run checks</Button>}
            {owner && !alreadyLive && (
              <Button className="w-auto" loading={publish.isPending} loadingLabel="Publishing..." onClick={() => publish.mutate({ version: latest, acknowledge: ack })}>
                <Rocket className="mr-2 h-[18px] w-[18px]" aria-hidden="true" />Publish version {latest}
              </Button>
            )}
            {owner && poc.status === "live" && (
              <Button variant="secondary" className="w-auto" loading={unpublish.isPending} loadingLabel="Removing..." onClick={() => unpublish.mutate()}>Unpublish</Button>
            )}
          </div>
          {owner && !alreadyLive && (
            <label className="flex items-center gap-2 text-body-sm">
              <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} className="h-4 w-4 accent-primary" />
              Publish even if the checks show warnings
            </label>
          )}
          {!owner && <p className="text-body-sm text-on-surface-muted">Only the startup owner can check, publish or unpublish.</p>}
        </div>
      )}
      {poc.status === "expired" && owner && (
        <Button className="w-auto self-start" loading={restore.isPending} loadingLabel="Restoring..." onClick={() => restore.mutate()}>Restore this demo</Button>
      )}
    </section>
  );
}
