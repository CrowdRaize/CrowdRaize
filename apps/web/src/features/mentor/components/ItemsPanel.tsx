import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { formatWhen } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { mentorMessage } from "../errors";
import type { useItems } from "../hooks";
import type { ActionItem, ItemStatus } from "../types";

const FILTERS: Array<[ItemStatus, string, string]> = [
  ["open", "Open", "Nothing open. Your mentor's next steps appear here."],
  ["done", "Done", "Nothing finished yet. Tick a step when you have done it."],
  ["dismissed", "Dismissed", "You have not dismissed anything."],
];
/** The mentor starts asking about an open item after this many days (`MENTOR_FOLLOWUP_DAYS`). */
const STALE_DAYS = 7;

function when(i: ActionItem): string {
  if (i.status === "done") return i.completed_at ? `Done ${formatWhen(i.completed_at)}` : "Done";
  if (i.status === "dismissed") return i.status_changed_at ? `Dismissed ${formatWhen(i.status_changed_at)}` : "Dismissed";
  if (!i.age_days) return "Added today";
  return `Open for ${i.age_days} day${i.age_days === 1 ? "" : "s"}`;
}

export function ItemsPanel({ query, busyId, onSet }: { query: ReturnType<typeof useItems>; busyId: string | null; onSet: (itemId: string, status: ItemStatus) => void }) {
  const [filter, setFilter] = useState<ItemStatus>("open");
  const all = query.data ?? [];
  const shown = all.filter((i) => i.status === filter);
  return (
    <section aria-label="Action items" className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-md shadow-card">
      <h2 className="font-title text-title-md">Action items</h2>
      <div role="group" aria-label="Filter action items" className="flex gap-1 rounded bg-surface-muted p-1">
        {FILTERS.map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-pressed={filter === key}
            onClick={() => setFilter(key)}
            className={`min-h-9 flex-1 rounded px-2 font-label text-label-md tabular-nums ${filter === key ? "bg-surface-card text-on-surface shadow-card" : "text-on-surface-muted hover:text-on-surface"}`}
          >
            {label}
            {query.data && ` (${all.filter((i) => i.status === key).length})`}
          </button>
        ))}
      </div>
      {query.isPending ? (
        <Loading label="Loading action items..." />
      ) : query.isError ? (
        <Alert title="Action items did not load">
          {mentorMessage(query.error)}{" "}
          <button type="button" onClick={() => void query.refetch()} className="font-label text-label-lg underline">
            Try again
          </button>
        </Alert>
      ) : shown.length === 0 ? (
        <p className="text-body-sm text-on-surface-muted">{FILTERS.find(([key]) => key === filter)![2]}</p>
      ) : (
        <ul className="flex flex-col divide-y divide-outline-variant lg:max-h-[60vh] lg:overflow-y-auto">
          {shown.map((i) => (
            <li key={i.id} className="flex flex-col gap-1 py-3 first:pt-0 last:pb-0">
              <p className="break-words text-body-md">{i.text}</p>
              <p className="break-words text-body-sm text-on-surface-muted">Done when: {i.measurable_outcome}</p>
              <p className={`text-body-sm tabular-nums ${(i.age_days ?? 0) >= STALE_DAYS ? "text-warning" : "text-on-surface-muted"}`}>{when(i)}</p>
              <div className="mt-1 flex flex-wrap gap-gutter-sm">
                {i.status === "open" ? (
                  <>
                    <Button variant="secondary" className="min-h-9 w-auto px-3 py-1" disabled={busyId !== null} aria-label={`Mark done: ${i.text}`} onClick={() => onSet(i.id, "done")}>
                      Mark done
                    </Button>
                    <Button variant="ghost" className="min-h-9 w-auto px-3 py-1" disabled={busyId !== null} aria-label={`Dismiss: ${i.text}`} onClick={() => onSet(i.id, "dismissed")}>
                      Dismiss
                    </Button>
                  </>
                ) : (
                  <Button variant="ghost" className="min-h-9 w-auto px-3 py-1" disabled={busyId !== null} aria-label={`Reopen: ${i.text}`} onClick={() => onSet(i.id, "open")}>
                    Reopen
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
