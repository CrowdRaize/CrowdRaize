import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { k, useContract } from "@/features/contracts/hooks";
import { useContractLive } from "@/features/contracts/realtime";
import type { Signature } from "@/features/contracts/types";
import { useLoadedConfig } from "@/features/platform/config-context";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { api } from "@/lib/api";
import { useAuthStore } from "@/stores/auth";
import { ContractFrame } from "../components/ContractFrame";

const POLL_MS = 3_000;

/** Where the signing service sends you back. Coming here proves nothing, so it only reads what the server recorded. */
export function SigningCompletePage() {
  const { id = "" } = useParams();
  const config = useLoadedConfig();
  const role = useAuthStore((s) => s.me?.role);
  const contract = useContract(id, (c) => (c?.status === "PENDING_SIGNATURES" ? POLL_MS : false));
  const pending = contract.data?.status === "PENDING_SIGNATURES";
  const signatures = useQuery({
    queryKey: [...k.one(id), "signatures"],
    queryFn: () => api<{ results: Signature[] }>(`/contracts/${id}/signatures`),
    enabled: pending,
    refetchInterval: POLL_MS,
  });
  useContractLive(id);
  if (contract.isPending) return <Loading label="Checking your signature..." />;
  if (contract.isError) return <LoadError error={contract.error} onRetry={() => contract.refetch()} what="This contract" />;

  const rows = signatures.data?.results ?? [];
  const mine = rows.find((row) => row.party === role)?.status;
  const { status } = contract.data;
  return (
    <ContractFrame id={id} title={`Signing · ${contract.data.title}`}>
      {!pending ? (
        ["DRAFT", "TERMINATED"].includes(status) ? (
          <Alert tone="warning" title="This contract is not being signed">The signing request has ended. Open the contract to see its state.</Alert>
        ) : (
          <Alert tone="success" title="Both of you have signed">The signed contract is saved. You can open it from the contract page.</Alert>
        )
      ) : mine === "signed" ? (
        <Alert tone="success" title="Your signature is recorded">
          {rows.every((row) => row.status === "signed") ? "Both signatures are in. The signed contract is being saved." : "We are waiting for the other party to sign."}
        </Alert>
      ) : mine === "declined" ? (
        <Alert tone="warning" title="You declined to sign">The contract will be closed.</Alert>
      ) : (
        <>
          <Loading label="Waiting for the signing service to confirm..." />
          <p className="text-body-sm text-on-surface-muted">This usually takes less than a minute. If you left without signing, open the contract and start again. You can close this page safely.</p>
        </>
      )}
      {signatures.isError && <Alert>We could not check the signatures. Trying again.</Alert>}
      <p className="text-body-sm text-on-surface-muted">{config.texts.legal_disclaimer}</p>
    </ContractFrame>
  );
}
