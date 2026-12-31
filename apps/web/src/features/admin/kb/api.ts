import type { DocumentInfo, Presign } from "@/features/onboarding/types";
import type { Page } from "@/features/platform/types";
import { api } from "@/lib/api";
import type { KnowledgeDoc, NewKnowledgeDoc } from "./types";

// Verified against mentor/api/urls.py and files/urls.py. The admin needs the `monitoring` permission.
export const listDocuments = (query: { status?: string; topic?: string; cursor: string | null }) => api<Page<KnowledgeDoc>>("/admin/kb/documents", { query: { ...query, limit: 20 } });
export const addDocument = (body: NewKnowledgeDoc) => api<KnowledgeDoc>("/admin/kb/documents", { method: "POST", body });
/** The reason goes in the body and is kept in the audit log. */
export const removeDocument = (id: string, reason: string) => api<void>(`/admin/kb/documents/${id}`, { method: "DELETE", body: { reason } });

export const presign = (body: { filename: string; size: number; mime: string }) => api<Presign>("/files/presign", { method: "POST", body: { kind: "kb_source", ...body } });
export const completeUpload = (id: string) => api<DocumentInfo>(`/files/${id}/complete`, { method: "POST" });
