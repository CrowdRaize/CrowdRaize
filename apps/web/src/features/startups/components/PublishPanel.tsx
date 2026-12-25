import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { ApiError } from "@/lib/api";
import { KIND_ORDER, MISSING_LABEL } from "../constants";
import { startupMessage } from "../errors";
import { useArtifacts, usePublish } from "../hooks";
import type { Startup } from "../types";
import { IssuerForm } from "./IssuerForm";

/** Final step at the end of the founder's startup cycle: optional legal entity / EIN, then publish live. */
export function PublishPanel({ startup }: { startup: Startup }) {
  const artifacts = useArtifacts(startup.id);
  const publish = usePublish(startup.id);
  const [error, setError] = useState<string | null>(null);
  const [missing, setMissing] = useState<string[]>([]);
  const [reviewed, setReviewed] = useState(false);

  const live = ["published", "funded", "closed"].includes(startup.status);
  const hasFlag = artifacts.data ? KIND_ORDER.some((k) => artifacts.data.kinds[k].latest?.quality?.status === "flagged") : false;

  async function onPublish() {
    setError(null);
    setMissing([]);
    try {
      await publish.mutateAsync(reviewed);
    } catch (e) {
      if (e instanceof ApiError && e.code === "not_ready_to_publish" && Array.isArray(e.details.missing)) {
        setMissing(e.details.missing as string[]);
      } else {
        setError(startupMessage(e));
      }
    }
  }

  return (
    <div className="mx-auto flex w-full max-w-[1080px] flex-col gap-gutter-lg">
      <IssuerForm s={startup} />

      {!live ? (
        <section className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
          <div>
            <h2 className="font-headline text-headline-sm">Publish live</h2>
            <p className="text-body-md text-on-surface-muted">
              Once you have reviewed your pitch, documents, and live demo above, publish your startup to make it visible to eligible investors. Legal entity &amp; EIN details above are optional.
            </p>
          </div>
          {error && <Alert>{error}</Alert>}
          {missing.length > 0 && (
            <Alert title="Not ready to publish yet">
              <ul className="list-disc pl-5">
                {missing.map((m) => (
                  <li key={m}>{MISSING_LABEL[m] ?? m}</li>
                ))}
              </ul>
            </Alert>
          )}
          {(hasFlag || missing.includes("flagged_unreviewed")) && (
            <label className="flex items-start gap-gutter-sm text-body-md">
              <input type="checkbox" className="mt-1 h-4 w-4" checked={reviewed} onChange={(e) => setReviewed(e.target.checked)} /> I reviewed the flagged documents and want to publish anyway.
            </label>
          )}
          <Button type="button" className="w-auto self-start" loading={publish.isPending} loadingLabel="Publishing..." onClick={onPublish}>
            Publish startup
          </Button>
        </section>
      ) : (
        <Alert tone="success" title="Your startup is live">
          Your startup is published and visible to eligible investors. You can still update your optional legal entity details above anytime.
        </Alert>
      )}
    </div>
  );
}
