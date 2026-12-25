import { api } from "@/lib/api";
import type { CvExtraction, DocKind, DocumentInfo, Eligibility, IdType, Presign, ProfileValues, ProfileView, StepKey, VerificationCase, WizardState } from "./types";

// Verified against onboarding/api/urls.py and onboarding/api/*.py.
export const getState = () => api<WizardState>("/onboarding/state");
export const getProfile = () => api<ProfileView>("/onboarding/profile");
export const patchProfile = (body: ProfileValues) => api<ProfileView>("/onboarding/profile", { method: "PATCH", body });
/** `identity` cannot be completed this way (`step_not_manual`); it completes when documents are submitted. */
export const completeStep = (key: Exclude<StepKey, "identity" | "cv">) => api<WizardState>(`/onboarding/steps/${key}/complete`, { method: "POST" });
export const getEligibility = () => api<Eligibility>("/onboarding/eligibility");

export const presign = (body: { kind: DocKind; filename: string; size: number; mime: string }) => api<Presign>("/onboarding/documents", { method: "POST", body });
export const completeUpload = (id: string) => api<DocumentInfo>(`/onboarding/documents/${id}/complete`, { method: "POST" });
export const getDocument = (id: string) => api<DocumentInfo>(`/files/${id}`);

export const startCvMap = (documentId: string) => api<{ cv_extraction_id: string; job_id: string; status: string }>(`/onboarding/documents/${documentId}/cv-map`, { method: "POST" });
export const getCv = (id: string) => api<CvExtraction>(`/onboarding/cv/${id}`);
export const applyCv = (id: string, accepted: Record<string, unknown>) => api<ProfileView>(`/onboarding/cv/${id}/apply`, { method: "POST", body: { accepted } });

export const submitVerification = (body: { id_document_type?: IdType; id_front?: string; id_back?: string; selfie?: string }) => api<VerificationCase>("/onboarding/verification", { method: "POST", body });
export const getVerification = () => api<VerificationCase>("/onboarding/verification");
export const continueVerification = () => api<void>("/onboarding/verification/continue", { method: "POST" });
