import { Bot } from "lucide-react";
import { Link } from "react-router";
import { EmptyState } from "@/features/milestones/components/Bits";
import { formatDate } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { Badge, DidNotLoad, LoadMore, PageTitle } from "../components/Bits";
import { CATEGORY_LABEL, DELIVERY_LABEL } from "../constants";
import { usePurchases } from "../hooks";
import type { Purchase } from "../types";

function state(p: Purchase): { text: string; tone: string } {
  if (p.status === "pending") return p.payment_started_at ? { text: "Payment in progress", tone: "bg-primary-container text-on-primary-container" } : { text: "Not paid yet", tone: "bg-warning-container text-on-warning-container" };
  return p.has_access ? { text: "Ready to use", tone: "bg-success-container text-on-success-container" } : { text: p.status === "refunded" ? "Refunded" : "Refund in progress", tone: "bg-surface-muted text-on-surface-muted" };
}

export function MyAgentsPage() {
  const list = usePurchases();
  const rows = list.data?.pages.flatMap((p) => p.results) ?? [];
  return (
    <div className="flex flex-col gap-gutter-lg">
      <PageTitle title="My agents" sub="Agents you have, ready to run or download." aside={<Link to="/marketplace" className="font-label text-label-lg text-primary hover:underline">Find more agents →</Link>} />
      {list.isPending ? (
        <Loading label="Loading your agents..." />
      ) : list.isError && !list.data ? (
        <DidNotLoad error={list.error} onRetry={list.refetch} />
      ) : rows.length === 0 ? (
        <EmptyState icon={<Bot className="h-8 w-8 text-on-surface-muted" aria-hidden="true" />} title="You don't have any agents yet">Agents you get in the marketplace appear here.</EmptyState>
      ) : (
        <ul className="divide-y divide-outline-variant rounded-md border border-outline-variant bg-surface-card">
          {rows.map((p) => {
            const s = state(p);
            return (
              <li key={p.id} className="flex flex-wrap items-center justify-between gap-gutter-sm p-gutter-md">
                <div className="min-w-0">
                  <Link to={`/marketplace/purchases/${p.id}`} className="break-words font-label text-label-lg text-primary hover:underline">{p.title}</Link>
                  <p className="text-body-sm text-on-surface-muted">{CATEGORY_LABEL[p.category]} · {DELIVERY_LABEL[p.delivery]} · {formatDate(p.paid_at ?? p.created_at)}</p>
                </div>
                <Badge tone={s.tone}>{s.text}</Badge>
              </li>
            );
          })}
        </ul>
      )}
      <LoadMore query={list} />
    </div>
  );
}
