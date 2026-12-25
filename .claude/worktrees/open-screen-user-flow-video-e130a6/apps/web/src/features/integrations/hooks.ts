import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useChannel } from "@/features/deals/realtime";
import type { SocketState } from "@/features/deals/realtime";
import * as api from "./api";
import type { Provider } from "./types";

export const k = {
  connections: (startupId: string) => ["integrations", "connections", startupId] as const,
  resources: (integrationId: string) => ["integrations", "resources", integrationId] as const,
  progress: (startupId: string) => ["startups", startupId, "progress"] as const,
};

export const useConnections = (startupId: string) =>
  useQuery({
    queryKey: k.connections(startupId),
    queryFn: () => api.listConnections(startupId),
    enabled: Boolean(startupId),
  });

export const useResources = (integrationId: string | undefined, enabled: boolean) =>
  useQuery({
    queryKey: k.resources(integrationId ?? ""),
    queryFn: () => api.listResources(integrationId!),
    enabled: Boolean(integrationId) && enabled,
  });

export function useStartOAuth(startupId: string) {
  return useMutation({
    mutationFn: (provider: Provider) => api.startOAuth(provider, startupId),
  });
}

export function useSetResources(startupId: string, integrationId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (resourceIds: string[]) => api.setResources(integrationId, resourceIds),
    onSuccess: async () => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: k.connections(startupId) }),
        qc.invalidateQueries({ queryKey: k.resources(integrationId) }),
        qc.invalidateQueries({ queryKey: k.progress(startupId) }),
      ]);
    },
  });
}

export function useSyncConnection(startupId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (integrationId: string) => api.syncConnection(integrationId),
    onSuccess: async () => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: k.connections(startupId) }),
        qc.invalidateQueries({ queryKey: k.progress(startupId) }),
      ]);
    },
  });
}

export function useDisconnectConnection(startupId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (integrationId: string) => api.disconnectConnection(integrationId),
    onSuccess: async () => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: k.connections(startupId) }),
        qc.invalidateQueries({ queryKey: k.progress(startupId) }),
      ]);
    },
  });
}

export const useStartupProgress = (startupId: string) =>
  useQuery({
    queryKey: k.progress(startupId),
    queryFn: () => api.getStartupProgress(startupId),
    enabled: Boolean(startupId),
  });

/** Registers live-refresh interest and listens for `progress.updated` on `progress:{startupId}`. */
export function useStartupProgressLive(startupId: string, enabled: boolean): SocketState {
  const qc = useQueryClient();
  const refetch = () => void qc.invalidateQueries({ queryKey: k.progress(startupId) });

  useEffect(() => {
    if (!startupId || !enabled) return;
    let active = true;
    const ping = () => {
      if (!active) return;
      void api.registerProgressLive(startupId).catch(() => {
        /* ignore transient live registration errors */
      });
    };
    ping();
    const timer = setInterval(ping, 120_000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [startupId, enabled]);

  return useChannel(
    startupId && enabled ? `progress:${startupId}` : null,
    (e) => {
      if (e.type === "progress.updated") refetch();
    },
    refetch,
  ).state;
}
