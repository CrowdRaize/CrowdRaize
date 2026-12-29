import { type InfiniteData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { Page } from "@/features/platform/types";
import * as api from "./api";
import type { ActionItem, ItemStatus, MentorMessage } from "./types";

export const k = {
  history: (id: string) => ["mentor", id, "history"] as const,
  items: (id: string) => ["mentor", id, "items"] as const,
};

export const useHistory = (id: string) =>
  useInfiniteQuery({ queryKey: k.history(id), queryFn: ({ pageParam }) => api.getHistory(id, pageParam), initialPageParam: null as string | null, getNextPageParam: (l) => l.next_cursor });

export const useItems = (id: string) => useQuery({ queryKey: k.items(id), queryFn: () => api.getItems(id) });

export function useAsk(id: string, onText: (text: string) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (content: string) => api.ask(id, content, onText),
    onSuccess: async ({ user_message, message }) => {
      await qc.cancelQueries({ queryKey: k.history(id) });
      qc.setQueryData<InfiniteData<Page<MentorMessage>, string | null>>(k.history(id), (old) => {
        const [first, ...rest] = old?.pages ?? [];
        if (!old || !first) return old;
        return { ...old, pages: [{ ...first, results: [message, user_message, ...first.results] }, ...rest] };
      });
      if (!qc.getQueryData(k.history(id))) void qc.invalidateQueries({ queryKey: k.history(id) }); // it had failed to load
      void qc.invalidateQueries({ queryKey: k.items(id) });
    },
    // After a lost connection or a second tab the answer may exist on the server, so look again.
    onError: () => Promise.all([qc.invalidateQueries({ queryKey: k.history(id) }), qc.invalidateQueries({ queryKey: k.items(id) })]),
  });
}

export function useSetItemStatus(id: string) {
  const qc = useQueryClient();
  const replace = (item: ActionItem) => {
    qc.setQueryData<ActionItem[]>(k.items(id), (old) => old?.map((i) => (i.id === item.id ? item : i)));
  };
  return useMutation({
    mutationFn: (v: { itemId: string; status: ItemStatus }) => api.setItemStatus(id, v.itemId, v.status),
    // The tick shows at once; if saving fails the item goes back and the list is read again (another device may have changed it).
    onMutate: async ({ itemId, status }) => {
      await qc.cancelQueries({ queryKey: k.items(id) });
      const before = qc.getQueryData<ActionItem[]>(k.items(id))?.find((i) => i.id === itemId);
      if (before) replace({ ...before, status });
      return before;
    },
    onSuccess: replace,
    onError: (_error, _variables, before) => {
      if (before) replace(before);
      return qc.invalidateQueries({ queryKey: k.items(id) });
    },
  });
}
