import { cn } from "@/lib/cn";
import type { ActionItem, ItemStatus, MentorStep } from "../types";

/** The steps of one answer. A tick marks the action item done; unticking opens it again. */
export function StepList({ steps, items, busyId, onSet }: { steps: MentorStep[]; items: Map<string, ActionItem>; busyId: string | null; onSet: (itemId: string, status: ItemStatus) => void }) {
  return (
    <ol aria-label="Next steps" className="flex flex-col divide-y divide-outline-variant rounded border border-outline-variant bg-surface">
      {steps.map((s, i) => {
        const status = items.get(s.item_id)?.status;
        const done = status === "done";
        const dismissed = status === "dismissed";
        return (
          <li key={`${s.item_id}-${i}`}>
            <label className={cn("flex items-start gap-gutter-sm p-3", status && !dismissed && "cursor-pointer")}>
              <input
                type="checkbox"
                className="mt-0.5 h-5 w-5 shrink-0 accent-primary"
                checked={done}
                disabled={!status || dismissed || busyId !== null}
                onChange={() => onSet(s.item_id, done ? "open" : "done")}
              />
              <span className="min-w-0 text-body-md">
                <span className={cn("block break-words", (done || dismissed) && "text-on-surface-muted line-through")}>{s.text}</span>
                <span className="block break-words text-body-sm text-on-surface-muted">Done when: {s.measurable_outcome}</span>
                {(dismissed || s.linked_existing) && <span className="block font-label text-label-sm text-on-surface-muted">{dismissed ? "Dismissed" : "Already on your list"}</span>}
              </span>
            </label>
          </li>
        );
      })}
    </ol>
  );
}
