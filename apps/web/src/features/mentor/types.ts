/** Mentor API objects (mentor/api/serializers.py). */
export type MentorRoute = "kb" | "web" | "none";
export type ItemStatus = "open" | "done" | "dismissed";

export type MentorStep = { text: string; measurable_outcome: string; item_id: string; linked_existing: boolean };
export type Citation = { type: "chunk" | "web"; ref: string; title: string; url?: string; snippet: string };

export type MentorMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  /** At most five; empty on the founder's own messages. */
  steps: MentorStep[];
  route: MentorRoute | null;
  confidence: number | null;
  citations: Citation[];
  ai_generated: boolean;
  ai_model: string;
  ai_prompt_version: string;
  advisory_scope: "information_only" | null;
  created_at: string;
};

export type Exchange = { user_message: MentorMessage; message: MentorMessage };

export type ActionItem = {
  id: string;
  text: string;
  measurable_outcome: string;
  status: ItemStatus;
  source_message: string;
  completed_at: string | null;
  created_at: string;
  status_changed_at: string | null;
  /** Whole days since it was created; null unless the item is open. */
  age_days: number | null;
};
