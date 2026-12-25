import type { ReactNode } from "react";
import { cn } from "@/lib/cn";
import { useAuthStore } from "@/stores/auth";

export function Metric({ label, value, note, tone }: { label: string; value: string; note?: string; tone?: "success" | "primary" }) {
  return (
    <div className="min-w-0 p-gutter-md lg:px-gutter-lg">
      <dt className="font-label text-label-sm uppercase text-on-surface-muted">{label}</dt>
      <dd className={cn("mt-1 font-headline text-headline-md", tone === "primary" ? "text-primary" : "text-on-surface")}>{value}</dd>
      {note && <p className={cn("text-body-sm", tone === "success" ? "font-medium text-success" : "text-on-surface-muted")}>{note}</p>}
    </div>
  );
}

export function Bar({ pct, tone, label }: { pct: number; tone: string; label: string }) {
  return (
    <div className="h-2.5 w-full overflow-hidden rounded-sm bg-surface-muted" role="img" aria-label={label}>
      <div className={cn("h-full rounded-sm", tone)} style={{ width: `${Math.max(0, Math.min(100, pct))}%` }} />
    </div>
  );
}

export function Section({ title, sub, aside, children, className }: { title: string; sub?: string; aside?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section aria-label={title} className={cn("flex flex-col gap-gutter-md p-gutter-lg", className)}>
      <div className="flex flex-wrap items-start justify-between gap-gutter-sm">
        <div>
          <h2 className="font-headline text-headline-sm">{title}</h2>
          {sub && <p className="text-body-sm text-on-surface-muted">{sub}</p>}
        </div>
        {aside}
      </div>
      {children}
    </section>
  );
}


const hello = () => {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
};

/** The greeting at the top of every dashboard. `fresh` switches to the first-visit wording for an account with no activity yet. */
export function Welcome({ fresh, returning, starter }: { fresh: boolean; returning: string; starter: string }) {
  const name = useAuthStore((s) => s.me?.full_name)?.split(" ")[0] ?? "";
  return (
    <section aria-label="Welcome" className="rounded-md bg-deep-navy px-gutter-lg py-gutter-lg text-on-navy">
      <h2 className="font-headline text-headline-md">
        {fresh ? "Welcome to CrowdRaise" : hello()}
        {name && `, ${name}`}
      </h2>
      <p className="mt-1 max-w-3xl text-body-md text-on-navy-muted">{fresh ? starter : returning}</p>
    </section>
  );
}
