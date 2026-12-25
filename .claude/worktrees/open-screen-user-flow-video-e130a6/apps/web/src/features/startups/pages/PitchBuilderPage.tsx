import { Check, Loader2, Send } from "lucide-react";
import { FormEvent, useEffect, useRef, useState } from "react";
import { Link, useOutletContext } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { AiGeneratedLabel } from "@/features/platform/components/AiGeneratedLabel";
import { cn } from "@/lib/cn";
import { StepEditor } from "../components/StepEditor";
import { TextArea } from "../components/StartupFields";
import { LoadError, Loading } from "../components/LoadState";
import { startupMessage } from "../errors";
import { useForceComplete, usePitch, useSendTurn } from "../hooks";
import type { PitchStep, Startup, StepKey } from "../types";

const MAX = 4000;

const dot: Record<PitchStep["status"], string> = {
  completed: "bg-success-container text-on-success-container",
  current: "bg-primary text-on-primary",
  pending: "bg-surface-muted text-on-surface-muted",
};

/** The AI pitch builder (Stitch v2_07): nine guided steps, one question at a time. */
export function PitchBuilderPage() {
  const startup = useOutletContext<Startup>();
  const q = usePitch(startup.id);
  const turn = useSendTurn(startup.id);
  const force = useForceComplete(startup.id);
  const [viewKey, setViewKey] = useState<StepKey | null>(null);
  const [editing, setEditing] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const transcriptLen = q.data?.transcript.length ?? 0;

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "nearest" });
  }, [transcriptLen, turn.isPending]);

  if (q.isPending) return <Loading label="Loading your pitch..." />;
  if (q.isError) return <LoadError error={q.error} onRetry={() => q.refetch()} what="The pitch builder" />;
  const s = q.data;
  const done = s.completed_at !== null;
  const active: StepKey | null = viewKey ?? s.current_step ?? s.steps[s.steps.length - 1]?.key ?? null;
  const step = s.steps.find((x) => x.key === active);
  const isCurrent = step?.status === "current";
  const entries = s.transcript.filter((t) => t.step === active);

  async function send(e: FormEvent) {
    e.preventDefault();
    const text = message.trim();
    if (!text || !active) return;
    setError(null);
    try {
      await turn.mutateAsync({ message: text, step: active });
      setMessage("");
      setViewKey(null);
    } catch (err) {
      setError(startupMessage(err)); // the message stays in the box so nothing is lost
    }
  }

  async function skip() {
    if (!active) return;
    setError(null);
    try {
      await force.mutateAsync(active);
      setViewKey(null);
    } catch (err) {
      setError(startupMessage(err));
    }
  }

  return (
    <div className="grid grid-cols-1 gap-gutter-lg lg:grid-cols-[240px_1fr]">
      <aside aria-label="Pitch steps" className="flex flex-col gap-gutter-sm">
        <div>
          <div className="mb-1 flex justify-between text-body-sm tabular-nums">
            <span className="text-on-surface-muted">Pitch progress</span>
            <span>{s.progress_pct}%</span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-surface-muted">
            <div className="h-full bg-electric-blue" style={{ width: `${s.progress_pct}%` }} />
          </div>
        </div>
        <ol className="flex flex-col gap-1">
          {s.steps.map((st, i) => (
            <li key={st.key}>
              <button
                type="button"
                disabled={st.status === "pending"}
                aria-current={st.key === active ? "step" : undefined}
                onClick={() => {
                  setViewKey(st.key);
                  setEditing(false);
                  setError(null);
                }}
                className={cn("flex w-full items-center gap-gutter-sm rounded p-2 text-left font-label text-label-md disabled:cursor-not-allowed disabled:opacity-60", st.key === active ? "bg-surface-muted" : "hover:bg-surface-muted")}
              >
                <span className={cn("flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-label-sm", dot[st.status])}>{st.status === "completed" ? <Check className="h-3.5 w-3.5" aria-label="Completed" /> : i + 1}</span>
                {st.title}
              </button>
            </li>
          ))}
        </ol>
      </aside>

      <section className="flex min-w-0 flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
        <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
          <h2 className="font-headline text-headline-sm">
            Step {s.steps.findIndex((x) => x.key === active) + 1} of {s.steps.length}: {step?.title}
          </h2>
          <AiGeneratedLabel />
        </div>

        {done && !viewKey && (
          <Alert tone="success" title="Pitch complete">
            All nine steps are done.{" "}
            <Link to={`/startups/${startup.id}/documents`} className="font-label text-label-lg underline">
              Generate your documents
            </Link>
          </Alert>
        )}
        {error && <Alert>{error}</Alert>}

        <div className="flex max-h-[420px] min-h-[160px] flex-col gap-gutter-sm overflow-y-auto rounded border border-outline-variant bg-surface p-gutter-md" role="log" aria-live="polite" aria-label="Conversation">
          {entries.length === 0 && step && <p className="text-body-md text-on-surface-muted">Waiting for your answer. Describe it in your own words; the assistant will ask follow-ups if something is missing.</p>}
          {entries.map((t) => (
            <div key={`${t.ts}-${t.role}`} className={cn("max-w-[85%] whitespace-pre-wrap rounded-md px-3 py-2 text-body-md", t.role === "founder" ? "self-end bg-primary text-on-primary" : "self-start bg-surface-card text-on-surface shadow-card")}>
              {t.content}
            </div>
          ))}
          {turn.isPending && (
            <p role="status" className="flex items-center gap-2 text-body-sm text-on-surface-muted">
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> The assistant is thinking...
            </p>
          )}
          <div ref={endRef} />
        </div>

        {step?.status === "completed" && !editing && (
          <div className="flex items-center justify-between gap-gutter-sm rounded bg-success-container p-gutter-md text-on-success-container">
            <span className="text-body-md">{step.forced ? "Skipped with gaps. You can still edit it." : "This step is complete."}</span>
            <Button type="button" variant="secondary" className="w-auto" onClick={() => setEditing(true)}>
              Edit answer
            </Button>
          </div>
        )}
        {step?.status === "completed" && editing && active && <StepEditor startupId={startup.id} stepKey={active} answer={s.answers[active]} onDone={() => setEditing(false)} />}

        {isCurrent && (
          <form onSubmit={send} className="flex flex-col gap-gutter-sm">
            <TextArea label="Your answer" rows={4} maxLength={MAX} value={message} onChange={(e) => setMessage(e.target.value)} placeholder="Type your answer..." disabled={turn.isPending} />
            <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
              <span className="text-body-sm tabular-nums text-on-surface-muted">
                {message.length}/{MAX}
              </span>
              <div className="flex flex-wrap gap-gutter-sm">
                {step?.can_force_complete && (
                  <Button type="button" variant="secondary" className="w-auto" loading={force.isPending} loadingLabel="Skipping..." onClick={skip}>
                    Skip this step
                  </Button>
                )}
                <Button type="submit" className="w-auto" disabled={!message.trim() || turn.isPending} loading={turn.isPending} loadingLabel="Sending...">
                  <Send className="h-4 w-4" aria-hidden="true" /> Send
                </Button>
              </div>
            </div>
            {step && step.followups > 0 && !step.can_force_complete && <p className="text-body-sm text-on-surface-muted">After two follow-up questions you can skip a step and fill the gap later.</p>}
          </form>
        )}
      </section>
    </div>
  );
}
