import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as api from "./api";
import type { StepKey } from "./types";

export const k = {
  list: ["startups", "list"] as const,
  one: (id: string) => ["startups", id] as const,
  pitch: (id: string) => ["startups", id, "pitch"] as const,
  artifacts: (id: string) => ["startups", id, "artifacts"] as const,
  pub: (id: string) => ["startups", id, "public"] as const,
};

export const useStartups = () =>
  useInfiniteQuery({ queryKey: k.list, queryFn: ({ pageParam }) => api.listStartups(pageParam), initialPageParam: null as string | null, getNextPageParam: (l) => l.next_cursor });

export const useStartup = (id: string) => useQuery({ queryKey: k.one(id), queryFn: () => api.getStartup(id) });
export const usePitch = (id: string) => useQuery({ queryKey: k.pitch(id), queryFn: () => api.getPitch(id) });
export const usePublicPitch = (id: string) => useQuery({ queryKey: k.pub(id), queryFn: () => api.getPublicPitch(id) });

/** Polls every 3 s while the server says documents are generating. */
export const useArtifacts = (id: string) =>
  useQuery({ queryKey: k.artifacts(id), queryFn: () => api.getArtifacts(id), refetchInterval: (q) => (q.state.data?.generating ? 3000 : false) });

/** A startup's status, progress and documents move together, so most writes refresh all of them. */
function useRefreshStartup(id: string) {
  const qc = useQueryClient();
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: k.one(id) }),
      qc.invalidateQueries({ queryKey: k.list }),
      qc.invalidateQueries({ queryKey: k.pub(id) }),
      qc.invalidateQueries({ queryKey: ["discovery", "feed"] }),
      qc.invalidateQueries({ queryKey: ["dashboards"] }),
    ]);
}

export const useCreateStartup = () => {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.createStartup,
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: k.list });
      void qc.invalidateQueries({ queryKey: ["dashboards"] });
    },
  });
};

export function useUpdateStartup(id: string) {
  const refresh = useRefreshStartup(id);
  return useMutation({ mutationFn: (b: Parameters<typeof api.updateStartup>[1]) => api.updateStartup(id, b), onSuccess: refresh });
}

export function useDeleteStartup(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.deleteStartup(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: k.list });
      void qc.invalidateQueries({ queryKey: ["dashboards"] });
    },
  });
}

export function useSendTurn(id: string) {
  const qc = useQueryClient();
  const refresh = useRefreshStartup(id);
  return useMutation({
    mutationFn: (b: { message: string; step?: StepKey }) => api.sendTurn(id, b),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: k.pitch(id) });
      await refresh();
    },
  });
}

export function useEditStep(id: string) {
  const qc = useQueryClient();
  const refresh = useRefreshStartup(id);
  return useMutation({
    mutationFn: (v: { key: StepKey; body: Parameters<typeof api.editStep>[2] }) => api.editStep(id, v.key, v.body),
    onSuccess: (session) => {
      qc.setQueryData(k.pitch(id), session);
      void qc.invalidateQueries({ queryKey: k.artifacts(id) });
      return refresh();
    },
  });
}

export function useForceComplete(id: string) {
  const qc = useQueryClient();
  const refresh = useRefreshStartup(id);
  return useMutation({
    mutationFn: (key: StepKey) => api.forceComplete(id, key),
    onSuccess: (session) => {
      qc.setQueryData(k.pitch(id), session);
      return refresh();
    },
  });
}

export function useGenerate(id: string) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: () => api.generateAll(id), onSuccess: () => qc.invalidateQueries({ queryKey: k.artifacts(id) }) });
}

export function useRequestArtifact(id: string) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: (kind: Parameters<typeof api.requestArtifact>[1]) => api.requestArtifact(id, kind), onSuccess: () => qc.invalidateQueries({ queryKey: k.artifacts(id) }) });
}

export function useRecheck(id: string) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: api.recheckArtifact, onSuccess: () => qc.invalidateQueries({ queryKey: k.artifacts(id) }) });
}

export function usePublish(id: string) {
  const refresh = useRefreshStartup(id);
  return useMutation({ mutationFn: (reviewed: boolean) => api.publishStartup(id, reviewed), onSuccess: refresh });
}

export function useSaveIssuer(id: string) {
  const refresh = useRefreshStartup(id);
  return useMutation({ mutationFn: (b: Parameters<typeof api.saveIssuer>[1]) => api.saveIssuer(id, b), onSuccess: refresh });
}

export const useRecordFormD = (id: string) => {
  const refresh = useRefreshStartup(id);
  return useMutation({ mutationFn: (b: Parameters<typeof api.recordFormD>[1]) => api.recordFormD(id, b), onSuccess: refresh });
};
