import { api } from "@/lib/api";
import type { ContractDetail, ContractStatus, ContractSummary, Dispute, DisputeOutcome, Page, PendingTermination, Transition } from "./types";

// Verified against contracts/api/urls.py, contracts/api/views.py and disputes/api/urls.py.
// Contracts are created by the backend when a deal is agreed (`deal.agreed`), so there is no create call here.
export const listContracts = (cursor?: string | null, status?: ContractStatus[]) =>
  api<Page<ContractSummary>>("/contracts", { query: { cursor: cursor ?? undefined, status: status?.join(",") || undefined } });
export const getContract = (id: string) => api<ContractDetail>(`/contracts/${id}`);
export const getHistory = (id: string, cursor?: string | null) => api<Page<Transition>>(`/contracts/${id}/history`, { query: { cursor: cursor ?? undefined } });

/** The next four writes need an `Idempotency-Key`; the caller keeps one key per attempt so a retry cannot repeat the action. */
export const requestTermination = (id: string, reason: string, key: string) =>
  api<PendingTermination & { contract_id: string }>(`/contracts/${id}/terminate`, { method: "POST", body: { reason }, idempotencyKey: key });
export const agreeTermination = (id: string, requestId: string, key: string) =>
  api<ContractDetail>(`/contracts/${id}/terminate/${requestId}/agree`, { method: "POST", idempotencyKey: key });

export const getDisputes = (id: string) => api<Page<Dispute>>(`/contracts/${id}/disputes`);
export const raiseDispute = (body: { contract_id: string; reason: string; requested_outcome?: DisputeOutcome; kind?: "standard" | "fraud_report" }, key: string) =>
  api<Dispute>("/disputes", {
    method: "POST",
    body: { subject_type: "contract", subject_id: body.contract_id, reason: body.reason, kind: body.kind ?? "standard", ...(body.requested_outcome ? { requested_outcome: body.requested_outcome } : {}) },
    idempotencyKey: key,
  });
/** Investor only, while the cooling-off window is open. */
export const withdrawFromContract = (id: string, reason: string, key: string) => api<Dispute>(`/contracts/${id}/withdraw`, { method: "POST", body: { reason }, idempotencyKey: key });
