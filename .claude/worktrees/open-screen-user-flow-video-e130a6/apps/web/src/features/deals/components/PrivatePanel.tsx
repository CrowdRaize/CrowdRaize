import { Lock, Sparkles } from "lucide-react";
import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { ApiError } from "@/lib/api";
import { cn } from "@/lib/cn";
import { AiGeneratedLabel } from "@/features/platform/components/AiGeneratedLabel";
import { useLoadedConfig } from "@/features/platform/config-context";
import { Loading } from "@/features/startups/components/LoadState";
import { formatWhen } from "@/features/platform/format";
import { dealMessage } from "../errors";
import { useAgentOutputs, useOutputAction, useRunAgent } from "../hooks";
import type { RoomLive } from "../realtime";
import { termLabel } from "../terms";
import type { AgentOutput, DealDetail } from "../types";

const SEVERITY_TONE = {
  high: "bg-error-container text-on-error-container",
  medium: "bg-warning-container text-on-warning-container",
  low: "bg-surface-muted text-on-surface-muted",
} as const;
const text = (v: unknown) => (typeof v === "string" ? v : "");

function Output({ o, dealId, onUse, locked }: { o: AgentOutput; dealId: string; onUse: (t: string) => void; locked: boolean }) {
  const action = useOutputAction(dealId);
  const c = o.content;
  const body = text(c.text) || text(c.reason);
  const label = o.kind === "flag" ? "Flag" : o.kind === "suggestion" ? "Suggestion" : o.kind === "deadlock_note" ? "Deadlock note" : "Analysis";
  const dismissed = o.status === "dismissed";
  return (
    <li className={cn("flex flex-col gap-gutter-xs rounded-md border border-outline-variant bg-surface p-gutter-sm text-body-sm", dismissed && "opacity-60")}>
      <div className="flex flex-wrap items-center gap-gutter-xs">
        <span className="font-label text-label-md">{label}</span>
        {o.kind === "flag" && typeof c.severity === "string" && c.severity in SEVERITY_TONE && (
          <span className={cn("rounded-full px-2 py-0.5 font-label text-label-sm", SEVERITY_TONE[c.severity as keyof typeof SEVERITY_TONE])}>{c.severity}</span>
        )}
        {o.kind === "flag" && typeof c.term_key === "string" && <span className="text-label-sm text-on-surface-muted">{termLabel(c.term_key)}</span>}
        {o.status === "used" && <span className="text-label-sm text-success">Used</span>}
        <span className="ml-auto text-label-sm text-on-surface-muted">{formatWhen(o.created_at)}</span>
      </div>
      <p className="whitespace-pre-wrap break-words">{body}</p>
      {o.kind === "suggestion" && text(c.rationale) && <p className="text-on-surface-muted">Why: {text(c.rationale)}</p>}
      {o.ai_generated && <AiGeneratedLabel />}
      {action.isError && <Alert>{dealMessage(action.error)}</Alert>}
      {!dismissed && (
        <div className="flex gap-gutter-xs pt-1">
          {o.kind === "suggestion" && o.status === "shown" && !locked && (
            <Button
              className="min-h-9 w-auto px-gutter-md py-1"
              loading={action.isPending}
              loadingLabel="Using..."
              onClick={() => action.mutate({ outputId: o.id, action: "use" }, { onSuccess: (r) => r && "text" in r && onUse(String(r.text)) })}
            >
              Use in chat
            </Button>
          )}
          {o.status === "shown" && (
            <Button variant="secondary" className="min-h-9 w-auto px-gutter-md py-1" onClick={() => action.mutate({ outputId: o.id, action: "dismiss" })}>
              Dismiss
            </Button>
          )}
        </div>
      )}
    </li>
  );
}

/** Private AI advisory panel visible only to the current party. */
export function PrivatePanel({ deal, live, onUse }: { deal: DealDetail; live: RoomLive; onUse: (text: string) => void }) {
  const config = useLoadedConfig();
  const outputs = useAgentOutputs(deal.id);
  const run = useRunAgent(deal.id);
  const [focus, setFocus] = useState("");
  const locked = deal.status === "abandoned";
  const items = outputs.data?.results ?? [];
  const error = run.isError
    ? dealMessage(run.error)
    : live.agentError
      ? dealMessage(new ApiError({ status: 400, code: live.agentError, message: "Your agent could not finish. Try again." }))
      : null;

  return (
    <section
      className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-md shadow-card lg:col-span-4"
      aria-label="AI advisory"
    >
      <div className="flex items-center justify-between gap-gutter-xs border-b border-outline-variant pb-gutter-sm">
        <h2 className="flex items-center gap-2 font-title text-title-md">
          <Sparkles className="h-4 w-4 text-primary" aria-hidden="true" /> AI advisory
        </h2>
        <span className="inline-flex items-center gap-1 rounded-full bg-surface-muted px-2.5 py-0.5 font-label text-label-sm text-on-surface-muted">
          <Lock className="h-3 w-3" aria-hidden="true" /> Private
        </span>
      </div>

      <p className="text-body-sm text-on-surface-muted">
        Only you can see your agent. {deal.counterpart.full_name} never sees what it says.{" "}
        <span className="text-label-sm">{config.texts.ai_info_disclaimer}</span>
      </p>

      {!locked && (
        <form
          className="flex flex-col gap-gutter-sm"
          onSubmit={(e) => {
            e.preventDefault();
            run.mutate(focus.trim() || undefined, { onSuccess: () => setFocus("") });
          }}
        >
          <TextField
            label="Ask your advisor (optional)"
            value={focus}
            maxLength={500}
            placeholder="e.g. Is the valuation cap fair?"
            onChange={(e) => setFocus(e.target.value)}
          />
          <Button type="submit" className="w-full" loading={run.isPending} loadingLabel="Asking...">
            <span className="inline-flex items-center gap-2">
              <Sparkles className="h-4 w-4" aria-hidden="true" /> Ask my agent
            </span>
          </Button>
        </form>
      )}

      {run.isSuccess && !error && <Alert tone="info">Your agent is working on it. The answer appears here in a moment.</Alert>}
      {error && <Alert>{error}</Alert>}

      {outputs.isPending ? (
        <Loading label="Loading advisory..." />
      ) : outputs.isError ? (
        <Alert>{dealMessage(outputs.error)}</Alert>
      ) : items.length === 0 ? (
        <p className="rounded-md bg-surface p-gutter-md text-center text-body-sm text-on-surface-muted">
          No advisory notes yet. Ask your agent to review the chat and current offer.
        </p>
      ) : (
        <ul className="flex max-h-[420px] flex-col gap-gutter-sm overflow-y-auto pr-1">
          {items.map((o) => (
            <Output key={o.id} o={o} dealId={deal.id} onUse={onUse} locked={locked} />
          ))}
        </ul>
      )}
    </section>
  );
}
