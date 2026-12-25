import { Link, useOutletContext, useParams } from "react-router";
import { StartDealButton } from "@/features/deals/components/StartDealButton";
import { useAuthStore } from "@/stores/auth";
import { LoadError, Loading } from "../components/LoadState";
import { PitchView } from "../components/PitchView";
import { PublishPanel } from "../components/PublishPanel";
import { usePublicPitch } from "../hooks";
import type { Startup } from "../types";

/** Inside the founder's Pitch Studio: the final "Review & publish" / "Live preview" tab. */
export function PreviewTab() {
  const { id = "" } = useParams();
  const startup = useOutletContext<Startup | undefined>();
  const q = usePublicPitch(id);
  if (q.isPending) return <Loading label="Loading preview..." />;
  if (q.isError) return <LoadError error={q.error} onRetry={() => q.refetch()} what="The preview" />;
  return (
    <div className="flex flex-col gap-gutter-lg">
      <PitchView data={q.data} />
      {startup && <PublishPanel startup={startup} />}
    </div>
  );
}

/** Standalone page for anyone signed in with access (investors follow shared links here). */
export function PublicPitchPage() {
  const { id = "" } = useParams();
  const q = usePublicPitch(id);
  const role = useAuthStore((s) => s.me?.role);
  return (
    <div className="flex flex-col gap-gutter-md">
      <Link to={role === "investor" ? "/discover" : "/app"} className="w-fit font-label text-label-md text-primary hover:underline">
        {role === "investor" ? "← Startup marketplace" : "← Dashboard"}
      </Link>
      {q.isPending ? (
        <Loading label="Loading pitch..." />
      ) : q.isError ? (
        <LoadError error={q.error} onRetry={() => q.refetch()} what="This pitch" />
      ) : (
        <PitchView
          data={q.data}
          actions={
            role === "investor" ? (
              <StartDealButton
                startupId={id}
                startupName={q.data.startup.name}
                fundingAskMinor={q.data.startup.funding_ask_minor}
                equityOfferedPct={q.data.startup.equity_offered_pct}
              />
            ) : undefined
          }
        />
      )}
    </div>
  );
}
