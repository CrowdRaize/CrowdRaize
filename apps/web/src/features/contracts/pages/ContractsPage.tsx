import { FileText } from "lucide-react";
import { Link } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { formatUsd } from "@/features/startups/money";
import { useAuthStore } from "@/stores/auth";
import { ContractStatusBadge } from "../components/StatusBadge";
import { nextAction } from "../constants";
import { useContracts } from "../hooks";

/** Stitch v2_13: the contracts hub. */
export function ContractsPage() {
  const role = (useAuthStore((s) => s.me?.role) === "investor" ? "investor" : "founder") as "founder" | "investor";
  const list = useContracts();
  const items = list.data?.pages.flatMap((p) => p.results) ?? [];
  const held = items.filter((c) => c.on_hold);
  return (
    <div className="flex flex-col gap-gutter-lg">
      <div>
        <h1 className="font-headline text-headline-md">Contracts</h1>
        <p className="text-body-md text-on-surface-muted">A contract is created automatically once both of you confirm the deal summary.</p>
      </div>
      {held.length > 0 && (
        <Alert tone="warning" title={`${held.length} contract${held.length === 1 ? " is" : "s are"} on hold`}>
          {held.map((c) => (
            <Link key={c.id} to={`/contracts/${c.id}`} className="mr-gutter-md font-label text-label-lg underline">
              {c.startup.name}
            </Link>
          ))}
        </Alert>
      )}
      {list.isPending ? (
        <Loading label="Loading your contracts..." />
      ) : list.isError ? (
        <LoadError error={list.error} onRetry={() => list.refetch()} what="Your contracts" />
      ) : items.length === 0 ? (
        <section className="flex flex-col items-center gap-gutter-sm rounded-md border border-outline-variant bg-surface-card p-section text-center shadow-card">
          <FileText className="h-8 w-8 text-on-surface-muted" aria-hidden="true" />
          <h2 className="font-headline text-headline-sm">No contracts yet</h2>
          <p className="max-w-[48ch] text-body-md text-on-surface-muted">When a deal is agreed, its contract appears here.</p>
          <Link to="/deals" className="font-label text-label-lg text-primary underline">Go to your deals</Link>
        </section>
      ) : (
        <section className="overflow-x-auto rounded-md border border-outline-variant bg-surface-card shadow-card">
          <table className="w-full min-w-[760px] border-collapse text-left tabular-nums">
            <thead className="border-b border-outline-variant bg-surface-muted">
              <tr>
                {["Contract", "Startup", "Other party", "Amount", "Status", ""].map((h, i) => (
                  <th key={i} scope="col" className={`px-gutter-lg py-gutter-sm font-label text-label-md text-on-surface-muted ${h === "Amount" ? "text-right" : ""}`}>
                    {h || <span className="sr-only">Next action</span>}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-outline-variant">
              {items.map((c) => (
                <tr key={c.id}>
                  <td className="px-gutter-lg py-gutter-md font-mono text-mono-md">CR-{c.id.slice(0, 8).toUpperCase()}</td>
                  <td className="px-gutter-lg py-gutter-md font-title text-title-md">{c.startup.name}</td>
                  <td className="px-gutter-lg py-gutter-md text-body-sm text-on-surface-muted">{c.counterpart?.full_name ?? "Not available"}</td>
                  <td className="px-gutter-lg py-gutter-md text-right">{formatUsd(c.amount_minor)}</td>
                  <td className="px-gutter-lg py-gutter-md">
                    <div className="flex flex-wrap items-center gap-gutter-xs">
                      <ContractStatusBadge status={c.status} />
                      {c.on_hold && <span className="rounded-full bg-warning-container px-2 py-0.5 font-label text-label-sm text-on-warning-container">On hold</span>}
                    </div>
                  </td>
                  <td className="px-gutter-lg py-gutter-md text-right">
                    <Link to={role === "investor" && !c.on_hold && ["AWAITING_FUNDING", "PARTIALLY_FUNDED"].includes(c.status) ? `/contracts/${c.id}/funding` : `/contracts/${c.id}`} className="inline-flex w-fit items-center gap-1 whitespace-nowrap rounded-md border border-primary px-gutter-md py-1.5 font-label text-label-md text-primary transition-colors hover:bg-primary hover:text-on-primary">
                      {nextAction(c.status, role, c.on_hold)} →
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {list.hasNextPage && (
        <Button variant="secondary" className="mx-auto w-auto" loading={list.isFetchingNextPage} loadingLabel="Loading..." onClick={() => list.fetchNextPage()}>
          Load more
        </Button>
      )}
    </div>
  );
}
