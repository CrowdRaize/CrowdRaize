import { useState } from "react";
import { useSearchParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { dollarsExact } from "@/features/dashboards/format";
import { formatWhen } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { parseUsdToMinor } from "@/features/startups/money";
import { DidNotLoad, LoadMore, PageTitle, Panel } from "../components/Bits";
import { LIMITS } from "../constants";
import { marketMessage } from "../errors";
import { useCreditHistory, useCredits, useTopUp } from "../hooks";
import type { CreditLine } from "../types";

const LINE: Record<CreditLine["type"], [string, string]> = { top_up: ["Credits added", "Payment returned"], agent_run: ["Agent run", "Agent run given back"], poc: ["Product demo", "Product demo given back"], other: ["Change", "Change undone"] };

function TopUp() {
  const [text, setText] = useState("20");
  const topUp = useTopUp();
  const amount = parseUsdToMinor(text);
  const bad = amount === null || amount < LIMITS.topUpMin || amount > LIMITS.topUp;
  return (
    <Panel title="Add credits">
      <form
        className="flex flex-col gap-gutter-md"
        onSubmit={(e) => {
          e.preventDefault();
          if (!bad) topUp.mutate(amount, { onSuccess: (r) => window.location.assign(r.checkout_url) });
        }}
      >
        <TextField label="Amount in US dollars" inputMode="decimal" value={text} onChange={(e) => setText(e.target.value)} error={text && bad ? `Enter ${dollarsExact(LIMITS.topUpMin)} to ${dollarsExact(LIMITS.topUp)}.` : undefined} />
        <p className="text-body-sm text-on-surface-muted">Credits pay for runs of agents. They can&rsquo;t be paid out or given to somebody else.</p>
        {topUp.isError && <Alert>{marketMessage(topUp.error)}</Alert>}
        <Button type="submit" className="w-auto self-start" disabled={bad} loading={topUp.isPending || topUp.isSuccess} loadingLabel="Opening the payment page...">Continue to payment</Button>
      </form>
    </Panel>
  );
}

export function CreditsPage() {
  const [params] = useSearchParams();
  const paid = params.get("result") === "success";
  const credits = useCredits(paid);
  const history = useCreditHistory();
  const rows = history.data?.pages.flatMap((p) => p.results) ?? [];
  const balance = credits.data?.balances[0];
  return (
    <div className="flex flex-col gap-gutter-lg">
      <PageTitle title="Credits" sub="Prepaid money for running agents." />
      {paid && <Alert tone="info">Your credits appear here as soon as the payment is confirmed.</Alert>}
      {credits.isPending ? (
        <Loading label="Loading your credits..." />
      ) : !credits.data ? (
        <DidNotLoad error={credits.error} onRetry={credits.refetch} />
      ) : (
        <div className="grid grid-cols-1 items-start gap-gutter-lg md:grid-cols-2">
          <Panel title="Available">
            <p className="font-headline text-headline-lg tabular-nums">{dollarsExact(balance?.available_minor ?? 0)}</p>
            {(balance?.reserved_minor ?? 0) > 0 && <p className="text-body-sm text-on-surface-muted">{dollarsExact(balance!.reserved_minor)} is kept aside for runs that are still going.</p>}
            {(balance?.amount_minor ?? 0) < 0 && <Alert tone="warning">Your balance is negative because a payment was returned. New credits fill it up first.</Alert>}
          </Panel>
          {credits.data.charging_enabled ? <TopUp /> : <Panel title="Runs are free right now"><p className="text-body-md">During the pilot you don&rsquo;t need credits to run agents.</p></Panel>}
        </div>
      )}
      <Panel title="History">
        {history.isPending ? (
          <Loading label="Loading history..." />
        ) : history.isError && !history.data ? (
          <DidNotLoad error={history.error} onRetry={history.refetch} />
        ) : rows.length === 0 ? (
          <p className="text-body-sm text-on-surface-muted">Nothing yet.</p>
        ) : (
          <ul className="divide-y divide-outline-variant text-body-md tabular-nums">
            {rows.map((r) => (
              <li key={r.id} className="flex justify-between gap-gutter-sm py-gutter-sm">
                <span>{LINE[r.type][r.is_reversal ? 1 : 0]}<span className="block text-body-sm text-on-surface-muted">{formatWhen(r.created_at)}</span></span>
                <span className="font-label">{r.amount_minor > 0 && "+"}{dollarsExact(r.amount_minor)}</span>
              </li>
            ))}
          </ul>
        )}
        <LoadMore query={history} />
      </Panel>
    </div>
  );
}
