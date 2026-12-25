import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/lib/api";
import * as api from "./api";
import type { DealDetail, History, Message, Summary, Term, TermList } from "./types";

export const k = {
  list: ["deals", "list"] as const,
  one: (id: string) => ["deals", id] as const,
  messages: (id: string) => ["deals", id, "messages"] as const,
  offers: (id: string) => ["deals", id, "offers"] as const,
  terms: (id: string) => ["deals", id, "terms"] as const,
  allowed: (id: string) => ["deals", id, "allowed"] as const,
  positions: (id: string) => ["deals", id, "positions"] as const,
  outputs: (id: string) => ["deals", id, "agent"] as const,
  sheet: (id: string) => ["deals", id, "termsheet"] as const,
  summary: (id: string) => ["deals", id, "summary"] as const,
};

export const useDeals = () =>
  useInfiniteQuery({ queryKey: k.list, queryFn: ({ pageParam }) => api.listDeals(pageParam), initialPageParam: null as string | null, getNextPageParam: (l) => l.next_cursor });

export const useDeal = (id: string) =>
  useQuery({
    queryKey: k.one(id),
    queryFn: () => api.getDeal(id),
    refetchInterval: (q) => (q.state.data?.status === "agreed" && !q.state.data.contract_id ? 3_000 : false),
  });
export const useMessages = (id: string) => useQuery({ queryKey: k.messages(id), queryFn: () => api.getMessages(id) });
export const useOffers = (id: string) => useQuery({ queryKey: k.offers(id), queryFn: () => api.getOffers(id) });
export const useTerms = (id: string) => useQuery({ queryKey: k.terms(id), queryFn: () => api.getTerms(id) });
export const useAllowedTerms = (id: string) => useQuery({ queryKey: k.allowed(id), queryFn: () => api.getAllowedTerms(id) });
export const usePositions = (id: string) => useQuery({ queryKey: k.positions(id), queryFn: () => api.getPositions(id) });
export const useAgentOutputs = (id: string) => useQuery({ queryKey: k.outputs(id), queryFn: () => api.getAgentOutputs(id) });
export const useTermSheet = (id: string) => useQuery({ queryKey: k.sheet(id), queryFn: () => api.getTermSheet(id) });

/** `404 not_found` means the deal has no summary yet; that is a normal state, not an error. */
export const useSummary = (id: string, hasSummary?: boolean) =>
  useQuery({
    queryKey: k.summary(id),
    // `has_summary: false` means there is nothing to fetch yet; skipping the request avoids a 404 in the console.
    enabled: hasSummary !== false,
    queryFn: async (): Promise<Summary | null> => {
      try {
        return await api.getSummary(id);
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
  });

// --- cache helpers shared by mutations and the real-time socket -----------------------------------------------------

/** Inserts or replaces a message by `seq`, keeping order. A pending REST reply and the socket's copy are the same row. */
export function mergeMessage(history: History | undefined, message: Message): History | undefined {
  if (!history) return history;
  const rest = history.results.filter((m) => m.seq !== message.seq);
  return { ...history, results: [...rest, message].sort((a, b) => a.seq - b.seq), latest_seq: Math.max(history.latest_seq, message.seq) };
}

export function mergeTerm(list: TermList | undefined, term: Term): TermList | undefined {
  if (!list) return list;
  const rest = list.terms.filter((t) => t.key !== term.key);
  return { ...list, terms: [...rest, term] };
}

export function useSendMessage(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: string) => api.sendMessage(id, body, crypto.randomUUID()),
    onSuccess: (m) => qc.setQueryData<History>(k.messages(id), (h) => mergeMessage(h, m)),
  });
}

export function useCreateDeal() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.createDeal,
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: k.list });
      void qc.invalidateQueries({ queryKey: ["dashboards"] });
    },
  });
}

export function useAbandon(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (reason: string) => api.abandonDeal(id, reason),
    onSuccess: (deal) => {
      qc.setQueryData<DealDetail>(k.one(id), deal);
      void qc.invalidateQueries({ queryKey: k.list });
      void qc.invalidateQueries({ queryKey: k.terms(id) });
      void qc.invalidateQueries({ queryKey: k.offers(id) });
      void qc.invalidateQueries({ queryKey: ["dashboards"] });
    },
  });
}

/** On a version conflict the other party's newer copy is the truth: reload the terms so the panel shows it. */
function useTermMutation<V>(id: string, fn: (v: V) => Promise<unknown>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: k.terms(id) }),
        qc.invalidateQueries({ queryKey: k.allowed(id) }),
        qc.invalidateQueries({ queryKey: k.sheet(id) }),
      ]),
    onError: (e) => {
      if (e instanceof ApiError && e.code === "version_conflict") void qc.invalidateQueries({ queryKey: k.terms(id) });
    },
  });
}

export const useProposeTerm = (id: string) => useTermMutation(id, (b: { key: string; value: unknown; base_version?: number }) => api.proposeTerm(id, b));
export const useRemoveTerm = (id: string) => useTermMutation(id, (v: { key: string; version: number }) => api.removeTerm(id, v.key, v.version));
export const useAgreeTerm = (id: string) => useTermMutation(id, (v: { key: string; version: number }) => api.agreeTerm(id, v.key, v.version));

export function useSavePositions(id: string) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: (p: Parameters<typeof api.putPositions>[1]) => api.putPositions(id, p), onSuccess: (data) => qc.setQueryData(k.positions(id), data) });
}

export function useRunAgent(id: string) {
  return useMutation({ mutationFn: (focus?: string) => api.runAgent(id, focus) });
}

export function useOutputAction(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { outputId: string; action: "use" | "dismiss" }) => (v.action === "use" ? api.applyOutput(id, v.outputId) : api.dismissOutput(id, v.outputId)),
    onSuccess: () => qc.invalidateQueries({ queryKey: k.outputs(id) }),
  });
}

function useSummaryMutation<V>(id: string, fn: (v: V) => Promise<Summary>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (s) => {
      qc.setQueryData(k.summary(id), s);
      void qc.invalidateQueries({ queryKey: k.one(id) });
      void qc.invalidateQueries({ queryKey: k.terms(id) });
      void qc.invalidateQueries({ queryKey: k.list });
      void qc.invalidateQueries({ queryKey: ["contracts", "list"] });
      void qc.invalidateQueries({ queryKey: ["dashboards"] });
    },
    onError: () => void qc.invalidateQueries({ queryKey: k.summary(id) }),
  });
}

export const useCreateSummary = (id: string) => useSummaryMutation(id, () => api.createSummary(id));
export const useConfirmSummary = (id: string) => useSummaryMutation(id, (version: number) => api.confirmSummary(id, version));
export const useRequestChanges = (id: string) => useSummaryMutation(id, (v: { version: number; message: string }) => api.requestSummaryChanges(id, v.version, v.message));

export function useSubmitOffer(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { investment_amount_minor: number; equity_pct?: string | null; note?: string }) => api.submitOffer(id, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: k.offers(id) });
      void qc.invalidateQueries({ queryKey: k.one(id) });
      void qc.invalidateQueries({ queryKey: k.terms(id) });
      void qc.invalidateQueries({ queryKey: k.sheet(id) });
      void qc.invalidateQueries({ queryKey: k.messages(id) });
      void qc.invalidateQueries({ queryKey: k.list });
      void qc.invalidateQueries({ queryKey: ["dashboards"] });
    },
  });
}

/** Creates (or reuses) the deal for `startupId` and immediately submits an investment offer to the founder. */
export function useSendDirectOffer(startupId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { investment_amount_minor: number; equity_pct?: string | null; note?: string }) => {
      const deal = await api.createDeal(startupId);
      const { offer } = await api.submitOffer(deal.id, body);
      return { deal, offer };
    },
    onSuccess: ({ deal }) => {
      void qc.invalidateQueries({ queryKey: k.offers(deal.id) });
      void qc.invalidateQueries({ queryKey: k.one(deal.id) });
      void qc.invalidateQueries({ queryKey: k.terms(deal.id) });
      void qc.invalidateQueries({ queryKey: k.sheet(deal.id) });
      void qc.invalidateQueries({ queryKey: k.messages(deal.id) });
      void qc.invalidateQueries({ queryKey: k.list });
      void qc.invalidateQueries({ queryKey: ["dashboards"] });
    },
  });
}

export function useRespondOffer(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: {
      offerId: string;
      action: "accept" | "reject" | "counter";
      rejection_reason?: string;
      investment_amount_minor?: number | null;
      equity_pct?: string | null;
      note?: string;
    }) => {
      const { offerId, ...body } = v;
      return api.respondOffer(id, offerId, body);
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: k.offers(id) });
      void qc.invalidateQueries({ queryKey: k.one(id) });
      void qc.invalidateQueries({ queryKey: k.terms(id) });
      void qc.invalidateQueries({ queryKey: k.sheet(id) });
      void qc.invalidateQueries({ queryKey: k.messages(id) });
      void qc.invalidateQueries({ queryKey: k.list });
      void qc.invalidateQueries({ queryKey: ["dashboards"] });
    },
  });
}

export function useFinalizeDeal(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.finalizeDeal(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: k.one(id) });
      void qc.invalidateQueries({ queryKey: k.offers(id) });
      void qc.invalidateQueries({ queryKey: k.summary(id) });
      void qc.invalidateQueries({ queryKey: k.terms(id) });
      void qc.invalidateQueries({ queryKey: k.messages(id) });
      void qc.invalidateQueries({ queryKey: k.list });
      void qc.invalidateQueries({ queryKey: ["contracts", "list"] });
      void qc.invalidateQueries({ queryKey: ["dashboards"] });
    },
  });
}
