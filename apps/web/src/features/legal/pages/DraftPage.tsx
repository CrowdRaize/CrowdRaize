import { useParams } from "react-router";
import { SigningPanel } from "@/features/contracts/components/SigningPanel";
import { useContract, useDraft } from "@/features/contracts/hooks";
import { useContractLive } from "@/features/contracts/realtime";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { useAuthStore } from "@/stores/auth";
import { ContractFrame } from "../components/ContractFrame";

/** The draft on its own page, with a list of clauses to jump to. */
export function DraftPage() {
  const { id = "" } = useParams();
  const role = useAuthStore((s) => s.me?.role);
  const contract = useContract(id);
  const draft = useDraft(id);
  useContractLive(id);
  if (contract.isPending) return <Loading label="Opening the draft..." />;
  if (contract.isError) return <LoadError error={contract.error} onRetry={() => contract.refetch()} what="This draft" />;
  const clauses = draft.data?.status === "ready" ? draft.data.clauses : [];
  return (
    <ContractFrame id={id} title={`Draft · ${contract.data.title}`}>
      <div className="grid grid-cols-1 items-start gap-gutter-lg lg:grid-cols-12">
        {clauses.length > 0 && (
          <nav aria-label="Clauses" className="flex max-h-[80vh] flex-col gap-1 overflow-y-auto rounded-md border border-outline-variant bg-surface-card p-gutter-md shadow-card lg:sticky lg:top-gutter-md lg:col-span-3">
            {clauses.map((clause) => (
              <a key={clause.id} href={`#clause-${encodeURIComponent(clause.id)}`} className="rounded px-3 py-2 font-label text-label-md text-on-surface-muted hover:bg-surface-muted">
                {clause.title}
              </a>
            ))}
          </nav>
        )}
        <div className="rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card lg:col-span-9">
          <SigningPanel contract={contract.data} party={role === "investor" ? "investor" : "founder"} />
        </div>
      </div>
    </ContractFrame>
  );
}
