export type Risk = { id: string; term_key: string | null; clause_ref: string | null; severity: "low" | "medium" | "high"; explanation: string; guidance: string };
export type LegalAnswer = { id: string; question: string; answer: string; created_at: string };
export type RiskReport = {
  id: string;
  source: "confirmed_summary" | "current_terms";
  jurisdiction_label: string;
  summary: string;
  risks: Risk[];
  created_at: string;
  disclaimer: string;
  /** Newest first. */
  qa: LegalAnswer[];
};
export type LegalJob = { id: string; status: "queued" | "running" | "succeeded" | "failed"; error: { code: string; message?: string } | null };
export type Briefing = {
  contract_version: number;
  protections: string[];
  obligations: string[];
  risks: string[];
  deadlines: { label: string; date: string }[];
  scenarios: { if: string; then: string }[];
  /** Starts with `disclaimer` and a blank line. */
  plain_text: string;
  created_at: string;
  disclaimer: string;
};
export type DealRecord = {
  contract_version: number;
  signed_pdf_sha256: string;
  signatures: { party: "founder" | "investor"; signed_at: string | null }[];
  created_at: string;
};
