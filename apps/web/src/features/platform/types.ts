export type Page<T> = { results: T[]; next_cursor: string | null };

/** `GET /notifications` item (notifications/serializers.py). `path` is an in-app route chosen by the server. */
export type Notification = {
  id: string;
  type: string;
  payload: Record<string, unknown>;
  title: string;
  body: string;
  path: string;
  read_at: string | null;
  created_at: string;
};

/** `GET /notifications/preferences` row. `channels` lists what the event supports; `mandatory` rows cannot be turned off. */
export type PreferenceRow = {
  event_type: string;
  title: string;
  category: string;
  category_title: string;
  channels: Array<"in_app" | "email" | "push">;
  mandatory: boolean;
  in_app: boolean;
  email: boolean;
  push: boolean;
};

export type AiBudgetLevel = "normal" | "alert" | "degrade_1" | "degrade_2" | "essential_only";

/** `GET /config` (platform/views.py). `features` keys are lower-case. */
export type PublicConfig = {
  product_name: string;
  api_version: string;
  provider_modes: Record<string, string>;
  payment_provider: "stripe" | "fake";
  support_email: string | null;
  features: Record<string, unknown> & { ai_budget_level?: AiBudgetLevel; ai_paused_until?: string | null };
  texts: { ai_generated_label: string; ai_info_disclaimer: string; legal_disclaimer: string };
};
