import { cn } from "@/lib/cn";
import { STEPS } from "../constants";
import type { ContractStatus } from "../types";

/** Stitch v2_14: where the contract is in its six stages. A terminated contract has no current stage. */
export function Stepper({ status }: { status: ContractStatus }) {
  const current = STEPS.findIndex((s) => s.states.includes(status));
  const ended = status === "TERMINATED";
  return (
    <ol className="grid grid-cols-2 gap-gutter-sm sm:grid-cols-6" aria-label="Contract progress">
      {STEPS.map((s, i) => {
        const done = !ended && (i < current || status === "COMPLETED");
        const now = !ended && i === current && status !== "COMPLETED";
        return (
          <li
            key={s.label}
            aria-current={now ? "step" : undefined}
            className={cn("rounded p-2 font-label text-label-sm", done ? "bg-success-container text-on-success-container" : now ? "bg-primary text-on-primary" : "bg-surface-muted text-on-surface-muted")}
          >
            {i + 1}. {s.label}
            {done && <span className="sr-only"> (done)</span>}
          </li>
        );
      })}
    </ol>
  );
}
