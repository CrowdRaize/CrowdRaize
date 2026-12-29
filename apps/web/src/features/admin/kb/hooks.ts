import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import * as api from "./api";

const all = ["admin", "kb"] as const;

/** Refreshes every 5 s while a document is still being indexed. */
export const useDocuments = (status: string, topic: string, enabled: boolean) =>
  useInfiniteQuery({
    queryKey: [...all, status, topic],
    queryFn: ({ pageParam }) => api.listDocuments({ status: status || undefined, topic: topic || undefined, cursor: pageParam }),
    initialPageParam: null as string | null,
    getNextPageParam: (l) => l.next_cursor,
    refetchInterval: (q) => (q.state.data?.pages.some((p) => p.results.some((d) => d.status === "pending")) ? 5000 : false),
    enabled,
  });

export function useAddDocument() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: api.addDocument, onSuccess: () => qc.invalidateQueries({ queryKey: all }) });
}

export function useRemoveDocument() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: (v: { id: string; reason: string }) => api.removeDocument(v.id, v.reason), onSuccess: () => qc.invalidateQueries({ queryKey: all }) });
}
