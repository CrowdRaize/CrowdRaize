export type KbTopic = "fundraising" | "pmf" | "gtm" | "legal_us" | "financial_modelling" | "other";
export type KbStatus = "pending" | "indexed" | "failed";

/** `GET /admin/kb/documents` item (mentor/api/serializers.py). */
export type KnowledgeDoc = {
  id: string;
  title: string;
  source: string;
  topic: KbTopic;
  status: KbStatus;
  failure_code: "extraction_failed" | "empty_text" | "text_too_large" | "index_failed" | null;
  chunk_count: number;
  /** Shipped with CrowdRaise rather than uploaded by an admin. */
  curated: boolean;
  created_by: { id: string; full_name: string } | null;
  created_at: string;
  indexed_at: string | null;
};

export type NewKnowledgeDoc = { document_id: string; title: string; source: string; topic: KbTopic; reason: string };

export const TOPIC_LABEL: Record<KbTopic, string> = {
  fundraising: "Fundraising",
  pmf: "Product-market fit",
  gtm: "Go to market",
  legal_us: "US legal basics",
  financial_modelling: "Financial modelling",
  other: "Other",
};
