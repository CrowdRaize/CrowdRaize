import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as api from "./api";
import type { PatchOp } from "./types";

export const k = {
  poc: (startupId: string) => ["poc", startupId] as const,
  versions: (pocId: string) => ["poc", "versions", pocId] as const,
  version: (pocId: string, v: number) => ["poc", "version", pocId, v] as const,
  members: (startupId: string) => ["poc", "members", startupId] as const,
};

/** Polls while the demo is being built, so the page flips to the draft by itself. */
export const usePoc = (startupId: string) =>
  useQuery({ queryKey: k.poc(startupId), queryFn: () => api.getPoc(startupId), refetchInterval: (q) => (q.state.data?.status === "generating" ? 3000 : false) });

export const useVersions = (pocId: string | undefined) =>
  useInfiniteQuery({
    queryKey: k.versions(pocId ?? ""),
    queryFn: ({ pageParam }) => api.listVersions(pocId!, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (l) => l.next_cursor,
    enabled: !!pocId,
  });
export const useVersion = (pocId: string | undefined, v: number | null | undefined) =>
  useQuery({ queryKey: k.version(pocId ?? "", v ?? 0), queryFn: () => api.getVersion(pocId!, v!), enabled: !!pocId && !!v });
export const useMembers = (startupId: string) => useQuery({ queryKey: k.members(startupId), queryFn: () => api.listMembers(startupId) });

/** Everything that changes after an edit, publish or undo: the PoC summary and its history. */
function useRefresh(startupId: string, pocId: string | undefined) {
  const qc = useQueryClient();
  return () => Promise.all([qc.invalidateQueries({ queryKey: k.poc(startupId) }), qc.invalidateQueries({ queryKey: ["poc", "versions", pocId ?? ""] }), qc.invalidateQueries({ queryKey: ["poc", "version", pocId ?? ""] })]);
}

export function useGenerate(startupId: string) {
  const refresh = useRefresh(startupId, undefined);
  return useMutation({ mutationFn: () => api.generate(startupId), onSuccess: refresh });
}
export function useVisualEdit(startupId: string, pocId: string) {
  const refresh = useRefresh(startupId, pocId);
  return useMutation({ mutationFn: (v: { base: number; patch: PatchOp[] }) => api.visualEdit(pocId, v.base, v.patch), onSuccess: refresh, onError: refresh });
}
export function useChatEdit(pocId: string) {
  return useMutation({ mutationFn: (v: { base: number; instruction: string }) => api.chatEdit(pocId, v.base, v.instruction) });
}
export function useDecideChatEdit(startupId: string, pocId: string) {
  const refresh = useRefresh(startupId, pocId);
  return {
    accept: useMutation({ mutationFn: (id: string) => api.acceptChatEdit(pocId, id), onSuccess: refresh, onError: refresh }),
    reject: useMutation({ mutationFn: (id: string) => api.rejectChatEdit(pocId, id) }),
  };
}
export function useUndo(startupId: string, pocId: string) {
  const refresh = useRefresh(startupId, pocId);
  return useMutation({ mutationFn: (base: number) => api.undo(pocId, base), onSuccess: refresh, onError: refresh });
}
export const usePreviewLink = (pocId: string) => useMutation({ mutationFn: (v?: number) => api.previewLink(pocId, v) });
export const useRunCheck = (pocId: string) => useMutation({ mutationFn: (v?: number) => api.runCheck(pocId, v) });
export function usePublish(startupId: string, pocId: string) {
  const refresh = useRefresh(startupId, pocId);
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { version: number; acknowledge: boolean }) => api.publish(pocId, v.version, v.acknowledge),
    onSuccess: () => Promise.all([refresh(), qc.invalidateQueries({ queryKey: ["startups"] })]),
  });
}
export function useUnpublish(startupId: string, pocId: string) {
  const refresh = useRefresh(startupId, pocId);
  const qc = useQueryClient();
  return useMutation({ mutationFn: () => api.unpublish(pocId), onSuccess: () => Promise.all([refresh(), qc.invalidateQueries({ queryKey: ["startups"] })]) });
}
export function useRestore(startupId: string, pocId: string) {
  const refresh = useRefresh(startupId, pocId);
  return useMutation({ mutationFn: () => api.restore(pocId), onSuccess: refresh });
}
export function useInvite(startupId: string) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: (email: string) => api.inviteMember(startupId, email), onSuccess: () => qc.invalidateQueries({ queryKey: k.members(startupId) }) });
}
export function useRemoveMember(startupId: string) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: (userId: string) => api.removeMember(startupId, userId), onSuccess: () => qc.invalidateQueries({ queryKey: k.members(startupId) }) });
}
