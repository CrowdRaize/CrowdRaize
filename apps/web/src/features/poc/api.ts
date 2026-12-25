import { api } from "@/lib/api";
import type { CheckResult, ChatPreview, Member, Page, PatchOp, PocSite, PreviewLink, VersionDetail, VersionSummary } from "./types";

export const getPoc = (startupId: string) => api<{ poc: PocSite | null }>(`/startups/${startupId}/poc`).then((r) => r.poc);
/** Starts generation from the pitch; the PoC then reports `generating` until it is a draft. */
export const generate = (startupId: string) => api<{ job_id: string }>(`/startups/${startupId}/poc`, { method: "POST" });

export const listVersions = (pocId: string, cursor?: string | null) => api<Page<VersionSummary>>(`/pocs/${pocId}/versions`, { query: { cursor: cursor ?? undefined, limit: 20 } });
export const getVersion = (pocId: string, v: number) => api<VersionDetail>(`/pocs/${pocId}/versions/${v}`);
export const undo = (pocId: string, baseVersion: number) => api<VersionDetail>(`/pocs/${pocId}/undo`, { method: "POST", body: { base_version: baseVersion } });

export const previewLink = (pocId: string, version?: number) => api<PreviewLink>(`/pocs/${pocId}/preview-link`, { method: "POST", body: version ? { version } : {} });
export const visualEdit = (pocId: string, baseVersion: number, patch: PatchOp[]) => api<VersionDetail>(`/pocs/${pocId}/edits/visual`, { method: "POST", body: { base_version: baseVersion, patch } });
export const chatEdit = (pocId: string, baseVersion: number, instruction: string) => api<ChatPreview>(`/pocs/${pocId}/edits/chat`, { method: "POST", body: { base_version: baseVersion, instruction } });
export const acceptChatEdit = (pocId: string, previewId: string) => api<VersionDetail>(`/pocs/${pocId}/edits/chat/${previewId}/accept`, { method: "POST" });
export const rejectChatEdit = (pocId: string, previewId: string) => api<{ status: "rejected" }>(`/pocs/${pocId}/edits/chat/${previewId}/reject`, { method: "POST" });

export const runCheck = (pocId: string, version?: number) => api<CheckResult>(`/pocs/${pocId}/check`, { method: "POST", body: version ? { version } : {} });
export const publish = (pocId: string, version: number, acknowledgeSoftFailures: boolean) =>
  api<{ poc_id: string; status: "live"; live_version: number; public_url: string; published_at: string }>(`/pocs/${pocId}/versions/${version}/publish`, { method: "POST", body: { acknowledge_soft_failures: acknowledgeSoftFailures } });
export const unpublish = (pocId: string) => api<{ status: "unpublished" }>(`/pocs/${pocId}/live`, { method: "DELETE" });
export const restore = (pocId: string) => api<unknown>(`/pocs/${pocId}/restore`, { method: "POST" });

export const listMembers = (startupId: string) => api<{ results: Member[] }>(`/startups/${startupId}/members`);
export const inviteMember = (startupId: string, email: string) => api<{ message: string }>(`/startups/${startupId}/members`, { method: "POST", body: { email } });
export const removeMember = (startupId: string, userId: string) => api<void>(`/startups/${startupId}/members/${userId}`, { method: "DELETE" });
