import { Lock, Scale } from "lucide-react";
import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { termLabel } from "@/features/deals/terms";
import { AiGeneratedLabel } from "@/features/platform/components/AiGeneratedLabel";
import { useLoadedConfig } from "@/features/platform/config-context";
import { formatWhen } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { cn } from "@/lib/cn";
import { jobMessage, legalMessage } from "../errors";
import { useLegalRisk } from "../hooks";
import type { Risk } from "../types";

const TONE = {
  high: "bg-error-container text-on-error-container",
  medium: "bg-warning-container text-on-warning-container",
  low: "bg-surface-muted text-on-surface-muted",
} as const;
const ORDER = { high: 0, medium: 1, low: 2 } as const;

function RiskItem({ risk }: { risk: Risk }) {
  return (
    <li className="flex flex-col gap-1 rounded border border-outline-variant bg-surface p-gutter-sm text-body-sm">
      <div className="flex flex-wrap items-center gap-gutter-xs">
        <span className={cn("rounded-full px-2 py-0.5 font-label text-label-sm capitalize", TONE[risk.severity])}>{risk.severity} risk</span>
        <span className="font-label text-label-md">{risk.term_key ? termLabel(risk.term_key) : risk.clause_ref}</span>
      </div>
      <p>{risk.explanation}</p>
      <p className="text-on-surface-muted">{risk.guidance}</p>
    </li>
  );
}

/** Private legal information for the signed-in party. The other party never sees the report or the questions. */
export function LegalPanel({ dealId, otherParty, locked = false }: { dealId: string; otherParty: string; locked?: boolean }) {
  const config = useLoadedConfig();
  const { report, start, job, ask, questions, running } = useLegalRisk(dealId);
  const [question, setQuestion] = useState("");
  const data = report.data;
  const failed = !running && job.data?.status === "failed" ? (jobMessage(job.data.error?.code ?? "") ?? "The analysis could not be finished. Try again.") : null;
  const startError = start.error ?? job.error;

  return (
    <section id="legal-guidance" aria-label="Legal guidance" className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-md shadow-card">
      <div className="flex flex-wrap items-center justify-between gap-gutter-xs border-b border-outline-variant pb-gutter-sm">
        <h2 className="flex items-center gap-2 font-title text-title-md">
          <Scale className="h-4 w-4 text-primary" aria-hidden="true" /> Legal guidance
        </h2>
        <span className="inline-flex items-center gap-1 rounded-full bg-surface-muted px-2.5 py-0.5 font-label text-label-sm text-on-surface-muted">
          <Lock className="h-3 w-3" aria-hidden="true" /> Private
        </span>
      </div>
      <p className="text-body-sm text-on-surface-muted">
        Only you can see this. {otherParty} never sees your report or your questions. <span>{data?.disclaimer ?? config.texts.legal_disclaimer}</span>
      </p>

      {report.isPending ? (
        <Loading label="Loading your legal guidance..." />
      ) : report.isError ? (
        <Alert>{legalMessage(report.error)}</Alert>
      ) : data ? (
        <div className="flex flex-col gap-gutter-sm">
          <div className="flex flex-wrap items-center gap-gutter-xs text-label-sm text-on-surface-muted">
            <AiGeneratedLabel />
            <span>
              {data.source === "confirmed_summary" ? "Based on the confirmed summary" : "Based on the terms at that time"} · {data.jurisdiction_label} · {formatWhen(data.created_at)}
            </span>
          </div>
          <p className="text-body-md">{data.summary}</p>
          {data.risks.length > 0 && (
            <ul aria-label="Risks" className="flex flex-col gap-gutter-sm">
              {[...data.risks].sort((a, b) => ORDER[a.severity] - ORDER[b.severity]).map((risk) => <RiskItem key={risk.id} risk={risk} />)}
            </ul>
          )}
        </div>
      ) : (
        <p className="text-body-sm text-on-surface-muted">You have no legal risk report for this deal yet.</p>
      )}

      {(startError || failed) && <Alert>{startError ? legalMessage(startError) : failed}</Alert>}
      {running && <Loading label="Reading the deal terms. This can take a minute..." />}
      {!locked && !report.isPending && (
        <Button variant={data ? "secondary" : "primary"} className="w-auto self-start" disabled={running} onClick={() => start.mutate()}>
          {data ? "Check again" : "Check my legal risks"}
        </Button>
      )}

      {!locked && (
        <form
          className="flex flex-col gap-gutter-xs border-t border-outline-variant pt-gutter-md"
          onSubmit={(e) => {
            e.preventDefault();
            ask.mutate(question.trim(), { onSuccess: () => setQuestion("") });
          }}
        >
          <label htmlFor="legal-question" className="font-label text-label-md">Ask a legal question</label>
          <textarea
            id="legal-question"
            rows={2}
            maxLength={1000}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="e.g. What is a liquidation preference?"
            className="rounded border border-outline-variant bg-surface p-gutter-sm text-body-sm"
          />
          {ask.isError && <Alert>{legalMessage(ask.error)}</Alert>}
          <Button type="submit" className="w-auto self-start" disabled={!question.trim()} loading={ask.isPending} loadingLabel="Asking...">
            Ask
          </Button>
        </form>
      )}
      {questions.length > 0 && (
        <ul aria-label="Your questions" className="flex max-h-[420px] flex-col gap-gutter-sm overflow-y-auto text-body-sm">
          {questions.map((row) => (
            <li key={row.id} className="flex flex-col gap-1 rounded border border-outline-variant bg-surface p-gutter-sm">
              <p className="font-label text-label-md">{row.question}</p>
              <p className="whitespace-pre-wrap">{row.answer}</p>
              <div><AiGeneratedLabel /></div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
