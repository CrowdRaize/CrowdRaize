export type StepKey = "basics" | "background" | "startup_history" | "preferences" | "cv" | "identity";
export type StepStatus = "pending" | "completed" | "skipped";

/** `GET /onboarding/state` and the response of every step action. */
export type WizardState = {
  steps: Array<{ key: StepKey; status: StepStatus }>;
  current_step: string;
  progress_pct: number;
  next_step: string | null;
};

export type Education = { institution: string; degree?: string; year?: number };
export type PriorStartup = { name: string; role?: string; years?: number; outcome?: string };

/** Flat profile; which keys exist depends on the role (onboarding/validation.py ROLE_FIELDS). */
export type ProfileValues = {
  full_name?: string;
  country?: string | null;
  state?: string;
  phone?: string | null;
  date_of_birth?: string | null;
  headline?: string;
  background?: string;
  skills?: string[];
  education?: Education[];
  startup_history?: PriorStartup[] | null;
  links?: { linkedin?: string; website?: string; github?: string };
  investor_type?: string;
  industries?: string[];
  stages?: string[];
  ticket_min_minor?: number | null;
  ticket_max_minor?: number | null;
  currency?: string;
  risk_appetite?: string | null;
};

export type ProfileView = { role: "founder" | "investor" | "engineer"; profile: ProfileValues; completeness_pct: number; missing_fields: string[] };

export type Eligibility = { eligible: boolean; reason: string | null; country: string | null; state: string; supported_countries: string[]; message: string | null };

export type DocKind = "cv" | "id_front" | "id_back" | "selfie";
export type Presign = { document_id: string; upload_url: string; fields: Record<string, string>; expires_at: string };
export type DocumentInfo = { id: string; kind: DocKind; filename: string; mime: string; size: number; upload_status: "presigned" | "uploaded"; scan_status: "pending" | "clean" | "infected" | "error" };

export type IdType = "drivers_licence" | "state_id" | "passport";
export type CaseStatus = "submitted" | "auto_passed" | "needs_review" | "document_requested" | "approved" | "rejected";
export type VerificationCase = {
  id: string;
  status: CaseStatus;
  attempt: number;
  id_document_type: IdType;
  reason: string;
  requested_documents: DocKind[];
  submitted_at: string;
  decided_at: string | null;
  pending_notice_sent: boolean;
};

export type CvExtraction = {
  id: string;
  document_id: string;
  status: "pending" | "extracted" | "failed" | "applied";
  error_code: string | null;
  truncated: boolean;
  suggested_fields: Record<string, unknown>;
  diff: Record<string, { current: unknown; suggested: unknown }>;
  ai_generated: true;
};
