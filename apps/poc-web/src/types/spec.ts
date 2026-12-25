export type TemplateKey =
  | "marketplace"
  | "saas_dashboard"
  | "ecommerce"
  | "booking"
  | "community"
  | "fintech_wallet"
  | "edtech_course"
  | "healthtech_appointment"
  | "logistics_tracking"
  | "generic";

export type LogoSpec =
  | { kind: "svg"; svg: string }
  | { kind: "image"; ref: string }
  | { kind: "none" };

export interface BrandingSpec {
  product_name: string;
  tagline?: string;
  logo: LogoSpec;
  colors: {
    primary: string;
    secondary: string;
    background: string;
    text: string;
  };
  font: string;
  tone: "professional" | "friendly" | "playful" | "bold";
}

export type FieldType =
  | "text"
  | "long_text"
  | "number"
  | "money"
  | "date"
  | "boolean"
  | "image"
  | "enum"
  | "reference";

export interface BaseEntityField {
  key: string;
  label: string;
  required: boolean;
  hidden: boolean;
}

export type EntityField =
  | (BaseEntityField & {
      type: "text" | "long_text" | "number" | "money" | "date" | "boolean" | "image";
    })
  | (BaseEntityField & {
      type: "enum";
      options: string[];
    })
  | (BaseEntityField & {
      type: "reference";
      ref_entity: string;
    });

export interface EntitySpec {
  key: string;
  label: string;
  display_field: string;
  fields: EntityField[];
}

export type PageType =
  | "landing"
  | "list"
  | "detail"
  | "form"
  | "dashboard"
  | "checkout"
  | "profile"
  | "content"
  | "order"
  | "hidden";

export type BlockSpec =
  | { type: "heading"; text: string }
  | { type: "text"; text: string }
  | { type: "image"; src: string; alt: string }
  | { type: "button"; label: string; flow: string }
  | { type: "button"; label: string; page: string }
  | { type: "feature_grid"; items: Array<{ title: string; text: string }> }
  | { type: "stats"; items: Array<{ label: string; value: string }> };

export type WidgetSpec =
  | {
      type: "stat";
      title: string;
      entity: string;
      aggregate: "count" | "sum" | "avg";
      field?: string;
    }
  | {
      type: "bar_chart" | "line_chart" | "pie_chart";
      title: string;
      entity: string;
      group_by: string;
      value: string;
    }
  | {
      type: "table";
      title: string;
      entity: string;
      columns: string[];
    };

export interface PageSpec {
  key: string;
  title: string;
  type: PageType;
  entity?: string;
  nav: {
    show: boolean;
    order: number;
  };
  visible_to?: string[];
  blocks?: BlockSpec[];
  widgets?: WidgetSpec[];
  form?: {
    fields: string[];
    submit_flow: string;
  };
  checkout?: {
    cart_entity: string;
    total_field: string;
    pay_flow: string;
  };
}

export interface FlowSpec {
  key: string;
  label: string;
  trigger: {
    type: "button" | "form_submit" | "page_load";
    page: string;
    element?: string;
  };
  steps: Array<Record<string, unknown>>;
}

export interface PersonaSpec {
  key: string;
  name: string;
  role_label: string;
  avatar_color: string;
}

export type SandboxPrimitive = string | number | boolean | null;

export interface SandboxRecord {
  id: string;
  [key: string]: SandboxPrimitive;
}

export interface PocSpec {
  schema_version: "poc_spec.v1";
  template: TemplateKey;
  currency: string;
  branding: BrandingSpec;
  entities: EntitySpec[];
  pages: PageSpec[];
  flows: FlowSpec[];
  sample_data: Record<string, SandboxRecord[]>;
  personas: PersonaSpec[];
}

export interface SpecEnvelope {
  poc_id: string;
  version: number | null;
  published_at: string | null;
  spec: PocSpec;
  ai_generated: boolean;
  preview?: boolean;
}

export interface SandboxState {
  persona: string | null;
  changed_records: number;
  max_changed_records: number;
}

export type FlowEffect =
  | { type: "navigate"; page: string }
  | { type: "toast"; level: "info" | "success" | "error"; message: string }
  | { type: "record_created"; entity: string; record: SandboxRecord }
  | { type: "record_updated"; entity: string; record: SandboxRecord }
  | { type: "payment_simulated"; amount: number; currency: string; label: string }
  | { type: "persona_changed"; persona: string };

export interface FlowRunResponse {
  ok: boolean;
  effects: FlowEffect[];
  persona: string | null;
}
