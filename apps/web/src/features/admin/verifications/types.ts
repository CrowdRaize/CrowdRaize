import type { CaseStatus, DocKind, IdType } from "@/features/onboarding/types";

export type VerificationDocKind = Extract<DocKind, "id_front" | "id_back" | "selfie">;
export type VerificationDecision = "approve" | "reject" | "request_document";

export type ChecksSummary = { pass: number; fail: number; uncertain: number };

export type AdminVerificationListItem = {
  id: string;
  user: {
    id: string;
    full_name: string;
    role: string;
    country: string | null;
    state: string | null;
  };
  status: CaseStatus;
  attempt: number;
  id_document_type: IdType | string;
  check_mode: string;
  confidence: string | null;
  checks_summary: ChecksSummary;
  queued_at: string | null;
  created_at: string;
  business_days_waiting: number | null;
};

export type VerificationCheckOutcome = {
  result: "pass" | "fail" | "uncertain";
  detail?: string;
  [key: string]: unknown;
};

export type AdminVerificationDetail = {
  id: string;
  status: CaseStatus;
  attempt: number;
  id_document_type: IdType | string;
  check_mode: string;
  checks: Record<string, VerificationCheckOutcome>;
  confidence: string | null;
  threshold: string;
  reason: string;
  requested_documents: VerificationDocKind[];
  reviewer: { id: string } | null;
  decided_at: string | null;
  queued_at: string | null;
  pending_notice_sent_at: string | null;
  images_deleted_at: string | null;
  documents: Record<VerificationDocKind, { id: string | null; available: boolean }>;
  applicant: {
    id: string;
    full_name: string;
    role: string;
    status: string;
    country: string | null;
    state: string;
    date_of_birth: string | null;
    profile: Record<string, unknown>;
  };
  cv: {
    latest_extraction_status: string;
    applied_fields: string[];
  } | null;
  history: Array<{
    id: string;
    attempt: number;
    status: CaseStatus;
    reason: string;
    decided_at: string | null;
  }>;
};

export type VerificationDocumentUrl = {
  url: string;
  expires_at: string;
};

export type DecisionPayload = {
  decision: VerificationDecision;
  reason: string;
  kinds?: VerificationDocKind[];
};
