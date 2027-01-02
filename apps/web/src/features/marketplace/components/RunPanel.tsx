import { useEffect, useState } from "react";
import { Link } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { dollarsExact } from "@/features/dashboards/format";
import { AiGeneratedLabel } from "@/features/platform/components/AiGeneratedLabel";
import { formatWhen } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { ApiError } from "@/lib/api";
import { RUN_LABEL, RUN_TONE } from "../constants";
import { marketMessage } from "../errors";
import { k, useCredits, useRefresh, useRun, useRuns, useStartRun } from "../hooks";
import { initialValues, readForm } from "../schema";
import type { PurchaseDetail } from "../types";
import { Badge, DidNotLoad, LoadMore, Panel } from "./Bits";
import { SchemaFields, ValueList } from "./Fields";

function Cost({ fee }: { fee: number }) {
  const credits = useCredits();
  const available = credits.data?.balances[0]?.available_minor;
  if (!fee) return <p className="text-body-sm text-on-surface-muted">Runs are free.</p>;
  return (
    <p className="text-body-sm text-on-surface-muted">
      {dollarsExact(fee)} from your credits, only if the run succeeds.{available !== undefined && ` You have ${dollarsExact(available)}.`}{" "}
      {available !== undefined && available < fee && <Link to="/marketplace/credits" className="font-label text-primary underline">Add credits</Link>}
    </p>
  );
}

export function RunForm({ purchase: p, onStarted }: { purchase: PurchaseDetail; onStarted: (runId: string) => void }) {
  const [values, setValues] = useState(() => initialValues(p.inputs_schema));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const start = useStartRun(p.id);
  return (
    <Panel title="Run this agent">
      <form
        noValidate
        className="flex flex-col gap-gutter-md"
        onSubmit={(e) => {
          e.preventDefault();
          const form = readForm(p.inputs_schema, values);
          setErrors(form.errors);
          const first = Object.keys(form.errors)[0];
          if (first) return document.getElementById(`input-${first}`)?.focus();
          start.mutate(form.inputs, {
            onSuccess: (r) => onStarted(r.run_id),
            onError: (error) => error instanceof ApiError && setErrors(Object.fromEntries(Object.entries(error.fieldErrors).map(([name, [text]]) => [name, text ?? ""]))),
          });
        }}
      >
        <SchemaFields schema={p.inputs_schema} values={values} errors={errors} onChange={(name, value) => setValues((now) => ({ ...now, [name]: value }))} />
        {start.isError && (
          <Alert>
            {marketMessage(start.error)}
            {start.error instanceof ApiError && start.error.code === "insufficient_credits" && <> <Link to="/marketplace/credits" className="font-label underline">Add credits</Link></>}
          </Alert>
        )}
        <Cost fee={p.per_run_fee_minor} />
        <Button type="submit" className="w-auto self-start" loading={start.isPending} loadingLabel="Starting...">Run</Button>
      </form>
    </Panel>
  );
}

export function RunResult({ purchase, runId }: { purchase: PurchaseDetail; runId: string }) {
  const run = useRun(runId);
  const r = run.data;
  // A finished run can change the purchase (it can be reviewed now), the history and the credits.
  const over = Boolean(r?.finished_at);
  const refresh = useRefresh(k.purchase(purchase.id), k.credits);
  useEffect(() => {
    if (over) void refresh();
  }, [over]); // `refresh` is new on every render
  return (
    <Panel title="Result" aside={r && <Badge tone={RUN_TONE[r.status]}>{RUN_LABEL[r.status]}</Badge>}>
      {run.isPending ? (
        <Loading label="Loading the run..." />
      ) : !r ? (
        <DidNotLoad error={run.error} onRetry={run.refetch} />
      ) : (
        <>
          <div aria-live="polite">
            {r.outputs ? (
              <div className="flex flex-col gap-gutter-md">{r.ai_generated && <div><AiGeneratedLabel /></div>}<ValueList schema={purchase.outputs_schema} values={r.outputs} /></div>
            ) : r.error ? (
              <Alert>{r.error.message} You were not charged.</Alert>
            ) : (
              <Loading label="The agent is working. You can leave this page; we'll tell you when it's done." />
            )}
          </div>
          <details className="text-body-sm">
            <summary className="w-fit cursor-pointer font-label text-label-md text-primary">What you sent</summary>
            <div className="pt-gutter-sm"><ValueList schema={purchase.inputs_schema} values={r.inputs} /></div>
          </details>
          {r.charge_status === "charged" && <p className="text-body-sm text-on-surface-muted">This run cost {dollarsExact(r.fee_minor)}.</p>}
        </>
      )}
    </Panel>
  );
}

export function RunHistory({ purchaseId, current }: { purchaseId: string; current?: string }) {
  const list = useRuns(purchaseId);
  const rows = list.data?.pages.flatMap((p) => p.results) ?? [];
  return (
    <Panel title="Earlier runs">
      {list.isPending ? (
        <Loading label="Loading runs..." />
      ) : list.isError && !list.data ? (
        <DidNotLoad error={list.error} onRetry={list.refetch} />
      ) : rows.length === 0 ? (
        <p className="text-body-sm text-on-surface-muted">No runs yet.</p>
      ) : (
        <ul className="divide-y divide-outline-variant text-body-sm">
          {rows.map((r) => (
            <li key={r.id} className="flex items-center justify-between gap-gutter-sm py-gutter-sm">
              <Link to={`/marketplace/purchases/${purchaseId}/runs/${r.id}`} aria-current={r.id === current ? "page" : undefined} className="font-label text-primary hover:underline aria-[current=page]:text-on-surface">{formatWhen(r.created_at)}</Link>
              <Badge tone={RUN_TONE[r.status]}>{RUN_LABEL[r.status]}</Badge>
            </li>
          ))}
        </ul>
      )}
      <LoadMore query={list} />
    </Panel>
  );
}
