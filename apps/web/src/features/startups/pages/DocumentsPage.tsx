import { ArrowRight, Download, FileText, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Link, useOutletContext } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { AiGeneratedLabel } from "@/features/platform/components/AiGeneratedLabel";
import { formatDate } from "@/features/platform/format";
import { LoadError, Loading } from "../components/LoadState";
import { KIND_LABEL, KIND_ORDER } from "../constants";
import { startupMessage } from "../errors";
import { getDownloadUrl } from "../api";
import { useArtifacts, useGenerate, useRecheck, useRequestArtifact } from "../hooks";
import type { ArtifactItem, ArtifactKind, Startup } from "../types";

const STATUS_TEXT: Record<ArtifactItem["status"], string> = { queued: "Queued", generating: "Generating...", ready: "Ready", failed: "Failed" };

function KindCard({ startup, kind, item, busy, history }: { startup: Startup; kind: ArtifactKind; item: ArtifactItem | null; busy: boolean; history: ArtifactItem[] }) {
  const request = useRequestArtifact(startup.id);
  const recheck = useRecheck(startup.id);
  const [error, setError] = useState<string | null>(null);
  const meta = KIND_LABEL[kind];
  const running = item?.status === "queued" || item?.status === "generating";

  async function run(fn: () => Promise<unknown>) {
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(startupMessage(e));
    }
  }
  async function download(a: ArtifactItem) {
    // The signed link is short-lived, so it is requested on click and opened straight away.
    await run(async () => {
      const { url } = await getDownloadUrl(a.id);
      window.open(url, "_blank", "noopener");
    });
  }

  return (
    <li className="flex flex-col gap-gutter-sm rounded border border-outline-variant bg-surface p-gutter-md">
      <div className="flex items-start justify-between gap-gutter-sm">
        <div>
          <p className="flex items-center gap-1.5 font-title text-title-md">
            <FileText className="h-[18px] w-[18px] text-on-surface-muted" aria-hidden="true" /> {meta.title}
          </p>
          <p className="text-body-sm text-on-surface-muted">{meta.note}</p>
        </div>
        {item && <span className="rounded-full bg-surface-muted px-2.5 py-0.5 font-label text-label-sm">{STATUS_TEXT[item.status]}</span>}
      </div>
      {item?.stale && item.status === "ready" && <p className="rounded bg-tertiary-container px-2 py-1 text-body-sm text-on-tertiary-container">Out of date: your pitch changed after this was generated.</p>}
      {item?.quality?.status === "flagged" && <p className="rounded bg-tertiary-container px-2 py-1 text-body-sm text-on-tertiary-container">Flagged by the quality check. Review it before publishing.</p>}
      {item?.status === "failed" && <p className="text-body-sm text-error">Generation failed. Try again.</p>}
      {error && <p className="text-body-sm text-error">{error}</p>}
      <div className="flex flex-wrap items-center gap-gutter-sm">
        {item?.status === "ready" && (
          <Button type="button" variant="secondary" className="w-auto" onClick={() => download(item)}>
            <Download className="h-4 w-4" aria-hidden="true" /> Download v{item.version}
          </Button>
        )}
        <Button type="button" variant="ghost" className="w-auto" disabled={busy || running} loading={request.isPending} loadingLabel="Starting..." onClick={() => run(() => request.mutateAsync(kind))}>
          <RefreshCw className="h-4 w-4" aria-hidden="true" /> {item ? "Regenerate" : "Generate"}
        </Button>
        {item?.status === "ready" && item.quality?.status === "flagged" && (
          <Button type="button" variant="ghost" className="w-auto" loading={recheck.isPending} loadingLabel="Checking..." onClick={() => run(() => recheck.mutateAsync(item.id))}>
            Re-check quality
          </Button>
        )}
      </div>
      {item && <p className="text-body-sm text-on-surface-muted">Version {item.version} · {formatDate(item.created_at)}{history.length > 1 ? ` · ${history.length} versions` : ""}</p>}
    </li>
  );
}

/** Data-room documents (Stitch v2_08 "Documents" and v2_07 step 3 "Validation check"). */
export function DocumentsPage() {
  const startup = useOutletContext<Startup>();
  const q = useArtifacts(startup.id);
  const generate = useGenerate(startup.id);
  const [error, setError] = useState<string | null>(null);

  if (q.isPending) return <Loading label="Loading documents..." />;
  if (q.isError) return <LoadError error={q.error} onRetry={() => q.refetch()} what="Documents" />;
  const v = q.data;
  const pitchDone = startup.progress_pct >= 100;
  const live = ["published", "funded", "closed"].includes(startup.status);

  async function onGenerate() {
    setError(null);
    try {
      await generate.mutateAsync();
    } catch (e) {
      setError(startupMessage(e));
    }
  }

  return (
    <div className="flex flex-col gap-gutter-lg">
      <section className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
        <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
          <h2 className="font-headline text-headline-sm">Data room documents</h2>
          <AiGeneratedLabel />
        </div>
        <p className="text-body-md text-on-surface-muted">Four documents are generated from your pitch. Generate them after the pitch is complete, and again whenever you edit it.</p>
        {!pitchDone && (
          <Alert tone="info" title="Finish your pitch first">
            Documents need all nine steps.{" "}
            <Link to={`/startups/${startup.id}/pitch`} className="font-label text-label-lg underline">
              Continue pitch
            </Link>
          </Alert>
        )}
        {error && <Alert>{error}</Alert>}
        {v.generating && (
          <p role="status" className="text-body-sm text-on-surface-muted">
            Generating... this page updates by itself.
          </p>
        )}
        <ul className="grid grid-cols-1 gap-gutter-md md:grid-cols-2">
          {KIND_ORDER.map((k) => (
            <KindCard key={k} startup={startup} kind={k} item={v.kinds[k].latest} history={v.kinds[k].history} busy={v.generating || !pitchDone} />
          ))}
        </ul>
        <Button type="button" className="w-auto self-start" disabled={!pitchDone || v.generating} loading={generate.isPending} loadingLabel="Starting..." onClick={onGenerate}>
          Generate all documents
        </Button>
      </section>

      {!live && (
        <section className="flex flex-wrap items-center justify-between gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
          <div>
            <h2 className="font-headline text-headline-sm">Ready to review and publish?</h2>
            <p className="text-body-md text-on-surface-muted">
              Finish your details, demo studio, and workspace setup, then review everything and publish on the final tab.
            </p>
          </div>
          <Link
            to={`/startups/${startup.id}/view`}
            className="inline-flex items-center gap-1.5 rounded bg-primary px-4 py-2 font-label text-label-md text-on-primary hover:bg-primary-hover"
          >
            Review &amp; publish <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </section>
      )}
      {live && (
        <Alert tone="success" title="Your startup is live">
          <Link to={`/startups/${startup.id}/view`} className="font-label text-label-lg underline">
            View your pitch page
          </Link>
        </Alert>
      )}
    </div>
  );
}
