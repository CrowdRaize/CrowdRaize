import { api } from "@/lib/api";
import type { FeeBreakdown, HeldPayment, Instructions, Page, Phase, Refund } from "./types";

export const getHeld = (contractId: string) => api<HeldPayment>(`/contracts/${contractId}/held-payment`);
export const getPhases = (contractId: string) => api<Page<Phase>>(`/contracts/${contractId}/phases`);
export const getFees = (contractId: string) => api<FeeBreakdown>(`/contracts/${contractId}/fees`);
export const getRefunds = (contractId: string) => api<Page<Refund>>(`/contracts/${contractId}/refunds`);

/** Creates the ACH payment request (or reuses a live one) and returns the hosted checkout link. Investor only; needs an Idempotency-Key. */
export const issueInstructions = (contractId: string, seq: number, key: string) =>
  api<Instructions>(`/contracts/${contractId}/phases/${seq}/funding-instructions`, { method: "POST", body: { method: "ach_debit" }, idempotencyKey: key });
