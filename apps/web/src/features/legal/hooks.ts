import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { k as contractKeys } from "@/features/contracts/hooks";
import { k as dealKeys } from "@/features/deals/hooks";
import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Briefing, DealRecord, LegalAnswer, LegalJob, RiskReport } from "./types";

export const riskKey = (dealId: string) => [...dealKeys.one(dealId), "legal"] as const;

/** `null` for a 404, which here means "there is none yet". */
async function orNull<T>(path: string): Promise<T | null> {
  try {
    return await api<T>(path);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
}

/** Your own report, the analysis that writes it, and your questions. Nobody else can read any of it. */
export function useLegalRisk(dealId: string) {
  const qc = useQueryClient();
  const path = `/deals/${dealId}/legal/risk`;
  const report = useQuery({ queryKey: riskKey(dealId), queryFn: () => orNull<RiskReport>(path) });
  const start = useMutation({ mutationFn: () => api<{ job_id: string }>(path, { method: "POST" }) });
  const jobId = start.data?.job_id;
  const job = useQuery({
    queryKey: ["jobs", jobId],
    enabled: Boolean(jobId),
    queryFn: async () => {
      const row = await api<LegalJob>(`/jobs/${jobId}`);
      if (row.status === "succeeded") await qc.invalidateQueries({ queryKey: riskKey(dealId) });
      return row;
    },
    refetchInterval: (q) => (q.state.data && ["succeeded", "failed"].includes(q.state.data.status) ? false : 2_000),
  });
  const [asked, setAsked] = useState<LegalAnswer[]>([]);
  const ask = useMutation({
    mutationFn: (question: string) => api<LegalAnswer>(`${path}/questions`, { method: "POST", body: { question } }),
    // The server lists questions with the report, so until there is one the answers are only kept here.
    onSuccess: (row) => {
      setAsked((old) => [row, ...old]);
      return qc.invalidateQueries({ queryKey: riskKey(dealId) });
    },
  });
  const running = start.isPending || (Boolean(jobId) && !job.isError && !["succeeded", "failed"].includes(job.data?.status ?? "queued"));
  const saved = report.data?.qa ?? [];
  const questions = [...asked.filter((row) => !saved.some((other) => other.id === row.id)), ...saved];
  return { report, start, job, ask, questions, running };
}

/** The server answers 404 until the briefing is written, so keep looking. */
export const useBriefing = (contractId: string) =>
  useQuery({
    queryKey: [...contractKeys.one(contractId), "briefing"],
    queryFn: () => orNull<Briefing>(`/contracts/${contractId}/briefing`),
    refetchInterval: (q) => (q.state.data === null ? 5_000 : false),
  });

export const useDealRecord = (contractId: string) =>
  useQuery({ queryKey: [...contractKeys.one(contractId), "record"], queryFn: () => orNull<DealRecord>(`/contracts/${contractId}/record`) });
