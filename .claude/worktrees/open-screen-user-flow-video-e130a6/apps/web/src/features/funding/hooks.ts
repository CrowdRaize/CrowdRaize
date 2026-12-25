import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import { k as contractKeys } from "@/features/contracts/hooks";
import * as api from "./api";

export const k = {
  held: (id: string) => ["funding", id, "held"] as const,
  phases: (id: string) => ["funding", id, "phases"] as const,
  fees: (id: string) => ["funding", id, "fees"] as const,
  refunds: (id: string) => ["funding", id, "refunds"] as const,
};

export const useHeld = (id: string) => useQuery({ queryKey: k.held(id), queryFn: () => api.getHeld(id) });
export const usePhases = (id: string) => useQuery({ queryKey: k.phases(id), queryFn: () => api.getPhases(id) });
export const useFees = (id: string) => useQuery({ queryKey: k.fees(id), queryFn: () => api.getFees(id) });
export const useRefunds = (id: string) => useQuery({ queryKey: k.refunds(id), queryFn: () => api.getRefunds(id) });

/**
 * Starts (or resumes) the ACH payment of one phase. The key is reused across a retry after a dropped connection so the
 * server answers with the first result; a server answer, good or bad, ends the attempt and the next click gets a new key.
 */
export function useIssueInstructions(contractId: string) {
  const qc = useQueryClient();
  const key = useRef<string | null>(null);
  return useMutation({
    mutationFn: (seq: number) => api.issueInstructions(contractId, seq, (key.current ??= crypto.randomUUID())),
    onSuccess: () => {
      key.current = null;
      return Promise.all([qc.invalidateQueries({ queryKey: k.phases(contractId) }), qc.invalidateQueries({ queryKey: contractKeys.one(contractId) })]);
    },
    onError: (e) => {
      if ((e as { status?: number }).status !== 0) key.current = null;
    },
  });
}
