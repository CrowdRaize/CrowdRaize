import { api } from "@/lib/api";
import type { AdminPage } from "@/features/dashboards/types";
import type { AdminVerificationDetail, AdminVerificationListItem, DecisionPayload, VerificationDocKind, VerificationDocumentUrl } from "./types";

export const listAdminVerifications = (params: { status?: string; limit?: number; cursor?: string | null }) =>
  api<AdminPage<AdminVerificationListItem>>("/admin/verifications", {
    query: {
      status: params.status || undefined,
      limit: params.limit ?? 20,
      cursor: params.cursor || undefined,
    },
  });

export const getAdminVerification = (caseId: string) =>
  api<AdminVerificationDetail>(`/admin/verifications/${caseId}`);

export const getVerificationDocument = (caseId: string, kind: VerificationDocKind) =>
  api<VerificationDocumentUrl>(`/admin/verifications/${caseId}/documents/${kind}`);

export const decideVerification = (caseId: string, body: DecisionPayload) =>
  api<AdminVerificationDetail>(`/admin/verifications/${caseId}/decision`, { method: "POST", body });
