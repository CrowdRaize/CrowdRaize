import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import { api as request } from "@/lib/api";
import * as api from "./api";
import type { ContractDetail, DisputeOutcome, DraftResponse } from "./types";

export const k = {
  list: ["contracts", "list"] as const,
  one: (id: string) => ["contracts", id] as const,
  history: (id: string) => ["contracts", id, "history"] as const,
  disputes: (id: string) => ["contracts", id, "disputes"] as const,
};

export const useContracts = () =>
  useInfiniteQuery({ queryKey: k.list, queryFn: ({ pageParam }) => api.listContracts(pageParam), initialPageParam: null as string | null, getNextPageParam: (l) => l.next_cursor });
export const useContract = (id: string, pollMs?: (c: ContractDetail | undefined) => number | false) =>
  useQuery({ queryKey: k.one(id), queryFn: () => api.getContract(id), refetchInterval: pollMs ? (q) => pollMs(q.state.data) : false });
export const useDraft = (id: string, pollMs: number | false = false) =>
  useQuery({ queryKey: [...k.one(id), "draft"], queryFn: () => request<DraftResponse>(`/contracts/${id}/draft`), refetchInterval: pollMs });
export const useHistory = (id: string) =>
  useInfiniteQuery({ queryKey: k.history(id), queryFn: ({ pageParam }) => api.getHistory(id, pageParam), initialPageParam: null as string | null, getNextPageParam: (l) => l.next_cursor });
export const useDisputes = (id: string) => useQuery({ queryKey: k.disputes(id), queryFn: () => api.getDisputes(id) });

/**
 * One `Idempotency-Key` per user action: a retry after a dropped connection reuses it (so the server answers with the
 * first result instead of acting twice); a finished action starts a fresh one.
 */
function useIdempotencyKey() {
  const key = useRef<string | null>(null);
  return { current: () => (key.current ??= crypto.randomUUID()), reset: () => void (key.current = null) };
}

function useRefreshContract(id: string) {
  const qc = useQueryClient();
  return () => Promise.all([qc.invalidateQueries({ queryKey: k.one(id) }), qc.invalidateQueries({ queryKey: k.list })]);
}

export function useRequestTermination(id: string) {
  const idem = useIdempotencyKey();
  const refresh = useRefreshContract(id);
  return useMutation({
    mutationFn: (reason: string) => api.requestTermination(id, reason, idem.current()),
    onSuccess: () => {
      idem.reset();
      return refresh();
    },
    onError: (e) => {
      if ((e as { status?: number }).status !== 0) idem.reset(); // a server answer is final; only a network failure is worth retrying with the same key
    },
  });
}

export function useAgreeTermination(id: string) {
  const idem = useIdempotencyKey();
  const qc = useQueryClient();
  const refresh = useRefreshContract(id);
  return useMutation({
    mutationFn: (requestId: string) => api.agreeTermination(id, requestId, idem.current()),
    onSuccess: (contract) => {
      idem.reset();
      qc.setQueryData(k.one(id), contract);
      void qc.invalidateQueries({ queryKey: k.history(id) });
      return refresh();
    },
    onError: (e) => {
      if ((e as { status?: number }).status !== 0) idem.reset();
      void refresh();
    },
  });
}

function useDisputeMutation<V>(id: string, fn: (v: V, key: string) => Promise<unknown>) {
  const idem = useIdempotencyKey();
  const qc = useQueryClient();
  const refresh = useRefreshContract(id);
  return useMutation({
    mutationFn: (v: V) => fn(v, idem.current()),
    onSuccess: () => {
      idem.reset();
      void qc.invalidateQueries({ queryKey: k.disputes(id) });
      void qc.invalidateQueries({ queryKey: k.history(id) });
      return refresh();
    },
    onError: (e) => {
      if ((e as { status?: number }).status !== 0) idem.reset();
    },
  });
}

export const useRaiseDispute = (id: string) =>
  useDisputeMutation(id, (v: { reason: string; requested_outcome?: DisputeOutcome }, key) => api.raiseDispute({ contract_id: id, ...v }, key));
export const useWithdraw = (id: string) => useDisputeMutation(id, (reason: string, key) => api.withdrawFromContract(id, reason, key));
