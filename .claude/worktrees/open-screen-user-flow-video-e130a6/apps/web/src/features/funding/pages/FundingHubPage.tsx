import { Link, useParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { useContract } from "@/features/contracts/hooks";
import { ContractStatusBadge } from "@/features/contracts/components/StatusBadge";
import { dollarsExact } from "@/features/dashboards/format";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { useAuthStore } from "@/stores/auth";
import { PayPanel } from "../components/PayPanel";
import { FeesPanel, PhasesTable, RefundsPanel, Stat } from "../components/Panels";
import { PAYABLE } from "../constants";
import { useHeld, usePhases } from "../hooks";

/**
 * Stitch v2_15: funding and held balance for one contract. The investor sees the next payable phase with the button that
 * starts the ACH debit; the founder sees the same schedule and the held balance read-only.
 */
export function FundingHubPage() {
  const { id = "" } = useParams();
  const role = useAuthStore((s) => s.me?.role);
  const contract = useContract(id);
  const held = useHeld(id);
  const phases = usePhases(id);

  if (contract.isPending || phases.isPending) return <Loading label="Opening funding..." />;
  if (contract.isError) return <LoadError error={contract.error} onRetry={() => contract.refetch()} what="This contract" />;
  if (phases.isError) return <LoadError error={phases.error} onRetry={() => phases.refetch()} what="The payment schedule" />;
  const c = contract.data;
  const rows = phases.data.results;
  const next = rows.find((p) => PAYABLE.includes(p.status));
  const paid = rows.filter((p) => p.status === "paid").reduce((n, p) => n + p.amount_minor, 0);
  const outstanding = rows.filter((p) => PAYABLE.includes(p.status)).reduce((n, p) => n + p.amount_minor, 0);

  return (
    <div className="flex flex-col gap-gutter-lg">
      <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
        <div className="flex flex-wrap items-center gap-gutter-md">
          <Link to={`/contracts/${id}`} className="font-label text-label-md text-primary hover:underline">← Contract</Link>
          <h1 className="font-title text-title-md">Funding and held balance · {c.title}</h1>
        </div>
        <ContractStatusBadge status={c.status} />
      </div>

      <Alert tone="info" title="USD and ACH only">US accredited-investor rules apply. Investments are paid by ACH bank debit into the contract&rsquo;s held-payment account.</Alert>
      {c.on_hold && <Alert tone="warning" title="This contract is on hold">Payments are paused until the hold is cleared.</Alert>}

      <dl className="grid grid-cols-1 divide-y divide-outline-variant rounded-md border border-outline-variant bg-surface-card sm:grid-cols-3 sm:divide-x sm:divide-y-0" aria-label="Held balance">
        <Stat label="Held balance" value={held.isPending ? "..." : held.isError ? "Unavailable" : dollarsExact(held.data.balance_minor)} note={held.data && !held.data.ready ? "Account is being set up" : held.data?.status === "closed" ? "Account closed" : "Held until milestones are approved"} />
        <Stat label="Paid to date" value={dollarsExact(paid)} />
        <Stat label="Still to pay" value={dollarsExact(outstanding)} />
      </dl>

      {role === "investor" && <PayPanel contractId={id} phase={next} onHold={c.on_hold} />}
      <PhasesTable phases={rows} />
      <div className="grid grid-cols-1 gap-gutter-lg lg:grid-cols-2">
        <FeesPanel contractId={id} role={role ?? "founder"} />
        <RefundsPanel contractId={id} />
      </div>
    </div>
  );
}
