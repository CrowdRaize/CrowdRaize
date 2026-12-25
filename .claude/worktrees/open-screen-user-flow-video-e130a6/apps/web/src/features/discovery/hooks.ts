import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as api from "./api";

export const k = { feed: (hide: boolean) => ["discovery", "feed", hide] as const, prefs: ["discovery", "prefs"] as const };

/** Scores are recomputed in the background after a preference change, so the feed is polled while the server says it is refreshing. */
export const useFeed = (hideEngaged: boolean) =>
  useInfiniteQuery({
    queryKey: k.feed(hideEngaged),
    queryFn: ({ pageParam }) => api.getFeed(pageParam, hideEngaged),
    initialPageParam: null as string | null,
    getNextPageParam: (l) => l.next_cursor,
    refetchInterval: (q) => (q.state.data?.pages[0]?.meta.scores_refreshing ? 4000 : false),
  });

export const usePreferences = (enabled: boolean) => useQuery({ queryKey: k.prefs, queryFn: api.getPreferences, enabled });

export function useSavePreferences() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.savePreferences,
    onSuccess: (prefs) => {
      qc.setQueryData(k.prefs, prefs);
      return qc.invalidateQueries({ queryKey: ["discovery", "feed"] });
    },
  });
}
