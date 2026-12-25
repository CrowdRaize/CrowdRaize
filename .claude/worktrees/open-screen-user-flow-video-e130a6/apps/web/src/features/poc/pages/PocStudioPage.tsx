import { Loader2, Sparkles } from "lucide-react";
import { useParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { useAuthStore } from "@/stores/auth";
import { EditPanel } from "../components/EditPanel";
import { StatusPanel } from "../components/StatusPanel";
import { TeamPanel } from "../components/TeamPanel";
import { VersionsPanel } from "../components/VersionsPanel";
import { EDITABLE } from "../constants";
import { pocMessage } from "../errors";
import { useGenerate, useMembers, usePoc } from "../hooks";

/**
 * The PoC Studio tab of a startup: build the interactive demo from the pitch, preview and refine it (visual or AI edits),
 * run the pre-publish checks, publish it, and manage who can edit. The generated demo itself is rendered by the PoC
 * runtime; this page never renders a demo spec.
 */
export function PocStudioPage() {
  const { id = "" } = useParams();
  const meId = useAuthStore((s) => s.me?.id) ?? "";
  const q = usePoc(id);
  const generate = useGenerate(id);
  const members = useMembers(id);
  const owner = !!members.data?.results.some((m) => m.user_id === meId && m.role === "owner");

  if (q.isPending) return <Loading label="Opening the studio..." />;
  if (q.isError) return <LoadError error={q.error} onRetry={() => q.refetch()} what="The demo studio" />;
  const poc = q.data;

  return (
    <div className="flex flex-col gap-gutter-lg">
      <div>
        <h1 className="font-headline text-headline-md">Live demo</h1>
        <p className="text-body-md text-on-surface-muted">Turn your pitch into an interactive demo investors can try, then refine it and publish it on your pitch page.</p>
      </div>

      {generate.isError && <Alert>{pocMessage(generate.error)}</Alert>}

      {!poc ? (
        <section className="flex flex-col items-start gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-xl">
          <Sparkles className="h-8 w-8 text-primary" aria-hidden="true" />
          <h2 className="font-headline text-headline-sm">Build a demo from your pitch</h2>
          <p className="max-w-[60ch] text-body-md text-on-surface-muted">We generate a working prototype from your finished pitch. You can edit it, preview it privately, and publish it when you are happy. It takes about a minute.</p>
          <Button className="w-auto" loading={generate.isPending} loadingLabel="Starting..." onClick={() => generate.mutate()}>Generate my demo</Button>
        </section>
      ) : poc.status === "generating" ? (
        <section className="flex items-center gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-xl" role="status">
          <Loader2 className="h-6 w-6 animate-spin text-primary" aria-hidden="true" />
          <div>
            <h2 className="font-headline text-headline-sm">Building your demo...</h2>
            <p className="text-body-md text-on-surface-muted">This page updates by itself when it is ready.</p>
          </div>
        </section>
      ) : (
        <>
          {poc.last_generation_error && poc.status === "draft" && !poc.latest_version && (
            <Alert title="The last build did not finish">{poc.last_generation_error.message ?? "Try again."}</Alert>
          )}
          <StatusPanel startupId={id} poc={poc} owner={owner} />
          {EDITABLE.includes(poc.status) && <EditPanel startupId={id} poc={poc} />}
          <VersionsPanel startupId={id} poc={poc} owner={owner} />
        </>
      )}
      <TeamPanel startupId={id} meId={meId} />
    </div>
  );
}
