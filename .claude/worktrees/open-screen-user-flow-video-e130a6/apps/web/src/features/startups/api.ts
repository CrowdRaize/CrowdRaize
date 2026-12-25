import { api } from "@/lib/api";
import type { ArtifactItem, ArtifactKind, ArtifactsView, PitchSession, PublicPitch, Startup, StartupPage, StepKey, TurnResult } from "./types";

// Verified against startups/urls.py and startups/views.py.
export const listStartups = (cursor?: string | null) => api<StartupPage>("/startups", { query: { cursor: cursor ?? undefined, limit: 20 } });
export const getStartup = (id: string) => api<Startup>(`/startups/${id}`);
export const createStartup = (body: { name: string; tagline?: string; industry: string; stage: string }) => api<Startup>("/startups", { method: "POST", body });
/** `version` is required; a stale one is `409 version_conflict`. Other fields (status, funding) are rejected. */
export const updateStartup = (id: string, body: { version: number; name?: string; tagline?: string; industry?: string; stage?: string }) => api<Startup>(`/startups/${id}`, { method: "PATCH", body });
export const deleteStartup = (id: string) => api<void>(`/startups/${id}`, { method: "DELETE" });

export const getPitch = (id: string) => api<PitchSession>(`/startups/${id}/pitch`);
/** Plain JSON turn. The `?stream=1` SSE replays an already finished reply, so it would not make the answer arrive sooner. */
export const sendTurn = (id: string, body: { message: string; step?: StepKey }) => api<TurnResult>(`/startups/${id}/pitch`, { method: "POST", body });
export const editStep = (id: string, key: StepKey, body: { text: string } | { structured: Record<string, unknown> }) => api<PitchSession>(`/startups/${id}/pitch/steps/${key}`, { method: "PATCH", body });
export const forceComplete = (id: string, key: StepKey) => api<PitchSession>(`/startups/${id}/pitch/steps/${key}/force-complete`, { method: "POST", body: {} });

export const getArtifacts = (id: string) => api<ArtifactsView>(`/startups/${id}/artifacts`);
export const generateAll = (id: string) => api<{ jobs: unknown[] }>(`/startups/${id}/generate`, { method: "POST" });
/** 202 `{job_id, artifact_id}` (the endpoint doc says `artifact`; the code returns `artifact_id`). */
export const requestArtifact = (id: string, kind: ArtifactKind) => api<{ job_id: string; artifact_id: string }>(`/startups/${id}/artifacts/${kind}`, { method: "POST" });
export const getDownloadUrl = (artifactId: string) => api<{ url: string; expires_at: string }>(`/artifacts/${artifactId}/download`);
export const recheckArtifact = (artifactId: string) => api<{ quality: ArtifactItem["quality"] }>(`/artifacts/${artifactId}/recheck`, { method: "POST" });

export const publishStartup = (id: string, reviewedFlagged: boolean) => api<Startup>(`/startups/${id}/publish`, { method: "POST", body: { reviewed_flagged: reviewedFlagged } });
export const getPublicPitch = (id: string) => api<PublicPitch>(`/startups/${id}/public`);

export const saveIssuer = (id: string, body: { legal_entity_name?: string; entity_state?: string; ein?: string }) => api<Startup>(`/startups/${id}/issuer`, { method: "PATCH", body });
export const revealEin = (id: string) => api<{ ein: string }>(`/startups/${id}/issuer/ein`);
export const recordFormD = (id: string, body: { reference: string; filed_at: string }) => api<Startup>(`/startups/${id}/form-d`, { method: "POST", body });
