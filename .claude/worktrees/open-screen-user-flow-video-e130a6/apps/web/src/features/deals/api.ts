import { api } from "@/lib/api";
import type {
  AgentPage,
  AllowedTerms,
  DealDetail,
  DealOffer,
  DealOfferList,
  DealPage,
  DealStatus,
  FinalizeDealResponse,
  History,
  Message,
  Positions,
  Summary,
  Term,
  TermList,
  TermSheet,
} from "./types";

// Verified against deals/api/urls.py and deals/api/views.py.
export const listDeals = (cursor?: string | null, status?: DealStatus[]) =>
  api<DealPage>("/deals", { query: { cursor: cursor ?? undefined, status: status?.join(",") || undefined } });
/** Investor only. 201 when created, 200 when the investor already has a deal on that startup. */
export const createDeal = (startupId: string) => api<DealDetail>("/deals", { method: "POST", body: { startup_id: startupId } });
export const getDeal = (id: string) => api<DealDetail>(`/deals/${id}`);
export const abandonDeal = (id: string, reason: string) => api<DealDetail>(`/deals/${id}/abandon`, { method: "POST", body: { reason } });

export const getMessages = (id: string, q: { after_seq?: number; before_seq?: number } = {}) => api<History>(`/deals/${id}/messages`, { query: q });
export const sendMessage = (id: string, body: string, clientId: string) => api<Message>(`/deals/${id}/messages`, { method: "POST", body: { body, client_id: clientId } });
export const markRead = (id: string, seq: number) => api<void>(`/deals/${id}/read`, { method: "POST", body: { seq } });

export const getTerms = (id: string) => api<TermList>(`/deals/${id}/terms`);
export const getAllowedTerms = (id: string, instrument?: string) => api<AllowedTerms>(`/deals/${id}/terms/allowed`, { query: { instrument } });
/** `base_version` is required when changing an existing term; a stale one is `409 version_conflict`. */
export const proposeTerm = (id: string, body: { key: string; value: unknown; base_version?: number }) => api<Term>(`/deals/${id}/terms`, { method: "POST", body });
export const removeTerm = (id: string, key: string, baseVersion: number) => api<void>(`/deals/${id}/terms/${key}`, { method: "DELETE", query: { base_version: baseVersion } });
export const agreeTerm = (id: string, key: string, version: number) => api<Term>(`/deals/${id}/terms/${key}/agree`, { method: "POST", body: { version } });

export const getPositions = (id: string) => api<Positions>(`/deals/${id}/positions`);
export const putPositions = (id: string, positions: { term_key: string; limit_value: string; direction: "min" | "max" }[]) =>
  api<Positions>(`/deals/${id}/positions`, { method: "PUT", body: { positions } });

export const runAgent = (id: string, focus?: string) => api<{ run_id: string; status: string }>(`/deals/${id}/agent`, { method: "POST", body: focus ? { focus } : {} });
export const getAgentOutputs = (id: string) => api<AgentPage>(`/deals/${id}/agent/outputs`);
export const applyOutput = (id: string, outputId: string) => api<{ id: string; status: string; text: string }>(`/deals/${id}/agent/outputs/${outputId}/use`, { method: "POST" });
export const dismissOutput = (id: string, outputId: string) => api<{ id: string; status: string }>(`/deals/${id}/agent/outputs/${outputId}/dismiss`, { method: "POST" });

export const getTermSheet = (id: string) => api<TermSheet>(`/deals/${id}/termsheet`);

export const getSummary = (id: string, version?: number) => api<Summary>(`/deals/${id}/summary`, { query: { version } });
export const createSummary = (id: string) => api<Summary>(`/deals/${id}/summary`, { method: "POST" });
export const confirmSummary = (id: string, version: number) => api<Summary>(`/deals/${id}/summary/${version}/confirm`, { method: "POST" });
export const requestSummaryChanges = (id: string, version: number, message: string) =>
  api<Summary>(`/deals/${id}/summary/${version}/request-changes`, { method: "POST", body: { message } });

export const getOffers = (id: string) => api<DealOfferList>(`/deals/${id}/offers`);
export const submitOffer = (
  id: string,
  body: { investment_amount_minor: number; equity_pct?: string | null; note?: string },
) => api<{ offer: DealOffer }>(`/deals/${id}/offers`, { method: "POST", body });
export const respondOffer = (
  id: string,
  offerId: string,
  body: {
    action: "accept" | "reject" | "counter";
    rejection_reason?: string;
    investment_amount_minor?: number | null;
    equity_pct?: string | null;
    note?: string;
  },
) => api<{ offer: DealOffer }>(`/deals/${id}/offers/${offerId}/respond`, { method: "POST", body });
export const finalizeDeal = (id: string) => api<FinalizeDealResponse>(`/deals/${id}/finalize`, { method: "POST" });
