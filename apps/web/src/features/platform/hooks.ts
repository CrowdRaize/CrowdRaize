import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuthStore } from "@/stores/auth";
import * as api from "./api";

export const keys = {
  config: ["config"] as const,
  unread: ["notifications", "unread-count"] as const,
  recent: ["notifications", "recent"] as const,
  list: (unread: boolean) => ["notifications", "list", unread ? "unread" : "all"] as const,
  prefs: ["notifications", "preferences"] as const,
};

export const useConfig = () => useQuery({ queryKey: keys.config, queryFn: api.getConfig, staleTime: 5 * 60_000 });

/** Polled once a minute and on focus. (The realtime gateway exists; wiring it is a later step.) */
export function useUnreadCount() {
  const signedIn = useAuthStore((s) => !!s.accessToken);
  return useQuery({ queryKey: keys.unread, queryFn: api.getUnreadCount, enabled: signedIn, refetchInterval: 60_000, refetchOnWindowFocus: true });
}

export const useRecentNotifications = (enabled: boolean) =>
  useQuery({ queryKey: keys.recent, queryFn: () => api.listNotifications({ limit: 10 }).then((p) => p.results), enabled });

export const useNotificationList = (unread: boolean) =>
  useInfiniteQuery({
    queryKey: keys.list(unread),
    queryFn: ({ pageParam }) => api.listNotifications({ cursor: pageParam, unread }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });

function useInvalidateNotifications() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: ["notifications"] });
}

export function useMarkRead() {
  const invalidate = useInvalidateNotifications();
  return useMutation({ mutationFn: api.markRead, onSuccess: invalidate });
}

export function useMarkAllRead() {
  const invalidate = useInvalidateNotifications();
  return useMutation({ mutationFn: api.markAllRead, onSuccess: invalidate });
}

export const usePreferences = () => useQuery({ queryKey: keys.prefs, queryFn: api.getPreferences });

export function useSavePreferences() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: api.savePreferences, onSuccess: (rows) => qc.setQueryData(keys.prefs, rows) });
}
