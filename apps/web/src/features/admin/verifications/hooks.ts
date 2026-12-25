import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { decideVerification, getAdminVerification, getVerificationDocument, listAdminVerifications } from "./api";
import type { DecisionPayload, VerificationDocKind } from "./types";

export const verificationKeys = {
  all: ["admin", "verifications"] as const,
  list: (status: string, cursor: string | null) => ["admin", "verifications", "list", status, cursor] as const,
  detail: (caseId: string) => ["admin", "verifications", "detail", caseId] as const,
  document: (caseId: string, kind: VerificationDocKind) => ["admin", "verifications", "document", caseId, kind] as const,
};

export const useAdminVerificationList = (status: string, cursor: string | null, enabled = true) =>
  useQuery({
    queryKey: verificationKeys.list(status, cursor),
    queryFn: () => listAdminVerifications({ status, limit: 20, cursor }),
    enabled,
  });

export const useAdminVerificationDetail = (caseId: string, enabled = true) =>
  useQuery({
    queryKey: verificationKeys.detail(caseId),
    queryFn: () => getAdminVerification(caseId),
    enabled: !!caseId && enabled,
  });

export const useVerificationDocument = (caseId: string, kind: VerificationDocKind, enabled: boolean) =>
  useQuery({
    queryKey: verificationKeys.document(caseId, kind),
    queryFn: () => getVerificationDocument(caseId, kind),
    enabled: !!caseId && enabled,
    retry: false,
    staleTime: 4 * 60 * 1000,
  });

export function useDecideVerification(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: DecisionPayload) => decideVerification(caseId, body),
    onSuccess: async (updated) => {
      qc.setQueryData(verificationKeys.detail(caseId), updated);
      await Promise.all([
        qc.invalidateQueries({ queryKey: verificationKeys.all }),
        qc.invalidateQueries({ queryKey: ["dashboards", "admin", "verifications"] }),
        qc.invalidateQueries({ queryKey: ["dashboards", "admin", "audit"] }),
      ]);
    },
  });
}
