import { Star } from "lucide-react";
import type { ReactNode } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { dollarsExact } from "@/features/dashboards/format";
import { marketMessage } from "../errors";

// Plain class strings, not `cn`: it takes `text-label-sm` for a colour and drops it when a text colour follows.
export const Badge = ({ tone = "bg-surface-muted text-on-surface-muted", children }: { tone?: string; children: ReactNode }) => <span className={`whitespace-nowrap rounded-full px-2 py-0.5 font-label text-label-sm ${tone}`}>{children}</span>;
export const Panel = ({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) => (
  <section aria-label={title} className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg">
    <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
      <h2 className="font-title text-title-md">{title}</h2>
      {aside}
    </div>
    {children}
  </section>
);
export const PageTitle = ({ title, sub, aside }: { title: string; sub?: ReactNode; aside?: ReactNode }) => (
  <div className="flex flex-wrap items-start justify-between gap-gutter-md">
    <div className="min-w-0">
      <h1 className="break-words font-headline text-headline-md">{title}</h1>
      {sub && <div className="text-body-md text-on-surface-muted">{sub}</div>}
    </div>
    {aside}
  </div>
);

export function DidNotLoad({ error, onRetry }: { error: unknown; onRetry: () => unknown }) {
  return (
    <Alert>
      {marketMessage(error)}{" "}
      <button type="button" onClick={() => void onRetry()} className="font-label text-label-lg underline">Try again</button>
    </Alert>
  );
}

export const LoadMore = ({ query }: { query: { hasNextPage: boolean; isFetchingNextPage: boolean; fetchNextPage: () => unknown } }) =>
  query.hasNextPage ? <Button variant="secondary" className="w-auto self-start" loading={query.isFetchingNextPage} loadingLabel="Loading..." onClick={() => void query.fetchNextPage()}>Load more</Button> : null;

export const perRun = (minor: number) => (minor > 0 ? `${dollarsExact(minor)} per run` : "Runs are free");
/** "Free during the pilot" while nothing is charged, otherwise the price. */
export const priceText = (item: { display: string | null; price_minor: number }) => (item.display ? item.display.replace(/^./, (c) => c.toUpperCase()) : item.price_minor ? dollarsExact(item.price_minor) : "Free");

export function Rating({ avg, count }: { avg: string | null; count: number }) {
  if (!count) return <span className="text-body-sm text-on-surface-muted">No reviews yet</span>;
  return (
    <span className="inline-flex items-center gap-1 text-body-sm">
      <Star className="h-4 w-4 fill-current text-warning" aria-hidden="true" />
      <span className="sr-only">Rated </span>
      <span className="font-label tabular-nums">{Number(avg).toFixed(1)}</span>
      <span className="text-on-surface-muted">({count} review{count === 1 ? "" : "s"})</span>
    </span>
  );
}

export const Stars = ({ rating }: { rating: number }) => (
  <span role="img" aria-label={`${rating} out of 5 stars`} className="inline-flex text-warning">
    {[1, 2, 3, 4, 5].map((n) => <Star key={n} className={`h-4 w-4 ${n <= rating ? "fill-current" : "opacity-40"}`} aria-hidden="true" />)}
  </span>
);
