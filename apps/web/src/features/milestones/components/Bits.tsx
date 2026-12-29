import type { ReactNode } from "react";
import { Alert } from "@/components/ui/Alert";
import { formatDate } from "@/features/platform/format";
import { cn } from "@/lib/cn";
import { STATUS_LABEL, STATUS_TONE } from "../constants";
import { milestoneMessage } from "../errors";
import type { MilestoneStatus } from "../types";

export function MilestoneBadge({ status }: { status: MilestoneStatus }) {
  // Not `cn`: it takes `text-label-sm` for a colour and drops it when a text colour follows.
  return <span className={`whitespace-nowrap rounded-full px-2 py-0.5 font-label text-label-sm ${STATUS_TONE[status]}`}>{STATUS_LABEL[status]}</span>;
}

export function DidNotLoad({ error, onRetry }: { error: unknown; onRetry: () => unknown }) {
  return (
    <Alert>
      {milestoneMessage(error)}{" "}
      <button type="button" onClick={() => void onRetry()} className="font-label text-label-lg underline">Try again</button>
    </Alert>
  );
}

export function PayoutHold({ until }: { until: string }) {
  return (
    <Alert tone="warning" title={`Payouts are on hold until ${formatDate(until)}`}>
      The founder&rsquo;s bank account was changed. Money is not sent until the hold ends; this protects both of you.
    </Alert>
  );
}

export function Amount({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className="flex justify-between gap-gutter-sm py-1">
      <dt className="text-on-surface-muted">{label}</dt>
      <dd className={cn("text-right", strong && "font-label text-label-lg")}>{value}</dd>
    </div>
  );
}

export function EmptyState({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col items-center gap-gutter-sm rounded-md border border-outline-variant bg-surface-card p-section text-center">
      {icon}
      <h2 className="font-headline text-headline-sm">{title}</h2>
      <p className="max-w-[48ch] text-body-md text-on-surface-muted">{children}</p>
    </section>
  );
}
