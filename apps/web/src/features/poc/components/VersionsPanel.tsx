import { History, Undo2 } from "lucide-react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import { formatDate } from "@/features/platform/format";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { CHECK_LABEL, CHECK_TONE, EDITABLE, SOURCE_LABEL } from "../constants";
import { pocMessage } from "../errors";
import { usePreviewLink, usePublish, useUndo, useVersions } from "../hooks";
import type { PocSite } from "../types";

/** Every saved version, newest first. Edits never overwrite: undo adds a copy of the parent version. */
export function VersionsPanel({ startupId, poc, owner }: { startupId: string; poc: PocSite; owner: boolean }) {
  const q = useVersions(poc.poc_id);
  const undo = useUndo(startupId, poc.poc_id);
  const preview = usePreviewLink(poc.poc_id);
  const publish = usePublish(startupId, poc.poc_id);
  const items = q.data?.pages.flatMap((p) => p.results) ?? [];
  const editable = EDITABLE.includes(poc.status);
  const error = [undo, preview, publish].find((m) => m.isError)?.error;
  const latest = items[0];

  return (
    <section aria-labelledby="h-versions" className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg">
      <div className="flex flex-wrap items-start justify-between gap-gutter-sm">
        <div>
          <h2 id="h-versions" className="font-headline text-headline-sm">Version history</h2>
          <p className="text-body-sm text-on-surface-muted">Every edit is saved as a new version, so nothing is lost.</p>
        </div>
        {editable && latest && latest.parent_version !== null && (
          <Button variant="secondary" className="w-auto" loading={undo.isPending} loadingLabel="Undoing..." onClick={() => undo.mutate(latest.version)}>
            <Undo2 className="mr-2 h-[18px] w-[18px]" aria-hidden="true" />Undo last change
          </Button>
        )}
      </div>
      {error !== undefined && <Alert>{pocMessage(error)}</Alert>}
      {preview.data && <p className="text-body-sm"><a href={preview.data.url} target="_blank" rel="noopener noreferrer" className="font-label text-label-lg text-primary underline">Open that version&rsquo;s preview</a></p>}
      {q.isPending ? <Loading label="Loading versions..." /> : q.isError ? <LoadError error={q.error} onRetry={() => q.refetch()} what="The version history" /> : items.length === 0 ? (
        <p className="flex items-center gap-2 text-body-sm text-on-surface-muted"><History className="h-4 w-4" aria-hidden="true" />No versions yet.</p>
      ) : (
        <ul className="divide-y divide-outline-variant">
          {items.map((v) => (
            <li key={v.version} className="flex flex-wrap items-center justify-between gap-gutter-sm py-3 first:pt-0 last:pb-0">
              <div>
                <p className="font-medium">
                  Version {v.version}
                  {v.is_live && <span className="ml-2 rounded-full bg-success-container px-2 py-0.5 font-label text-label-sm text-on-success-container">Live</span>}
                </p>
                <p className="text-body-sm text-on-surface-muted">{SOURCE_LABEL[v.edit_source] ?? v.edit_source}{v.created_by_name && ` by ${v.created_by_name}`} · {formatDate(v.created_at)}</p>
              </div>
              <div className="flex flex-wrap items-center gap-gutter-sm">
                <span className={cn("rounded-full px-2 py-0.5 font-label text-label-sm", CHECK_TONE[v.check_status ?? "pending"])}>{CHECK_LABEL[v.check_status ?? "pending"]}</span>
                {editable && <button type="button" onClick={() => preview.mutate(v.version)} aria-label={`Preview version ${v.version}`} className="font-label text-label-md text-primary hover:underline">Preview</button>}
                {editable && owner && !v.is_live && v.version !== poc.latest_version && <button type="button" onClick={() => publish.mutate({ version: v.version, acknowledge: false })} aria-label={`Publish version ${v.version}`} className="font-label text-label-md text-primary hover:underline">Publish</button>}
              </div>
            </li>
          ))}
        </ul>
      )}
      {q.hasNextPage && <Button variant="secondary" className="w-auto self-start" loading={q.isFetchingNextPage} loadingLabel="Loading..." onClick={() => q.fetchNextPage()}>Show older versions</Button>}
    </section>
  );
}
