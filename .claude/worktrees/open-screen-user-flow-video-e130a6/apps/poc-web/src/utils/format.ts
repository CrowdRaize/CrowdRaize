import type {
  EntityField,
  EntitySpec,
  FlowSpec,
  PocSpec,
  SandboxPrimitive,
  SandboxRecord,
} from "../types/spec";

export function formatMoney(value: unknown, currency: string): string {
  const num = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(num)) return "—";
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: currency || "USD",
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(num);
  } catch {
    return `${currency || "USD"} ${num.toFixed(2)}`;
  }
}

export function formatNumber(value: unknown): string {
  const num = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(num)) return "—";
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(num);
}

export function getRecordDisplayLabel(
  record: SandboxRecord | undefined,
  entity: EntitySpec | undefined,
): string {
  if (!record) return "Unknown";
  if (entity) {
    const val = record[entity.display_field];
    if (val !== null && val !== undefined && String(val).trim() !== "") {
      return String(val);
    }
  }
  return record.id;
}

export function formatFieldValue(
  value: SandboxPrimitive | undefined,
  field: EntityField,
  currency: string,
  recordsByEntity: Record<string, SandboxRecord[]>,
  entitiesByKey: Record<string, EntitySpec>,
): string {
  if (value === null || value === undefined || value === "") {
    return "—";
  }
  switch (field.type) {
    case "money":
      return formatMoney(value, currency);
    case "number":
      return formatNumber(value);
    case "boolean":
      return value ? "Yes" : "No";
    case "date":
      return String(value);
    case "reference": {
      const refList = recordsByEntity[field.ref_entity] ?? [];
      const refEnt = entitiesByKey[field.ref_entity];
      const match = refList.find((r) => r.id === String(value));
      return match ? getRecordDisplayLabel(match, refEnt) : String(value);
    }
    default:
      return String(value);
  }
}

const HEX_COLOR_RE = /^#[0-9A-Fa-f]{6}$/;

export function getSafeAccentColor(hex: string | undefined): string {
  if (!hex || !HEX_COLOR_RE.test(hex)) {
    return "#174A80";
  }
  // Ensure sufficient contrast on white by checking relative luminance.
  const r = parseInt(hex.slice(1, 3), 16) / 255;
  const g = parseInt(hex.slice(3, 5), 16) / 255;
  const b = parseInt(hex.slice(5, 7), 16) / 255;
  const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  if (lum > 0.65) {
    return "#174A80";
  }
  return hex;
}

export function sanitizeSvgMarkup(svg: string): string {
  // Defensive client-side sanitization on top of server-side poc_spec sanitization.
  return svg
    .replace(/<script[\s\S]*?>[\s\S]*?<\/script>/gi, "")
    .replace(/<foreignObject[\s\S]*?>[\s\S]*?<\/foreignObject>/gi, "")
    .replace(/\son[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, "")
    .replace(/javascript:/gi, "");
}

function collectInputVars(node: unknown, out: Set<string>): void {
  if (!node || typeof node !== "object") return;
  if (Array.isArray(node)) {
    for (const item of node) collectInputVars(item, out);
    return;
  }
  const obj = node as Record<string, unknown>;
  if (typeof obj.var === "string" && obj.var.startsWith("inputs.")) {
    const key = obj.var.slice("inputs.".length).split(".")[0];
    if (key) out.add(key);
  }
  for (const val of Object.values(obj)) {
    collectInputVars(val, out);
  }
}

export function extractFlowInputKeys(flow: FlowSpec | undefined): string[] {
  if (!flow) return [];
  const keys = new Set<string>();
  for (const step of flow.steps) {
    collectInputVars(step, keys);
  }
  return Array.from(keys);
}

export function findEntityField(
  spec: PocSpec,
  fieldKey: string,
  preferredEntity?: string,
): EntityField | undefined {
  if (preferredEntity) {
    const ent = spec.entities.find((e) => e.key === preferredEntity);
    const match = ent?.fields.find((f) => f.key === fieldKey);
    if (match) return match;
  }
  for (const ent of spec.entities) {
    const match = ent.fields.find((f) => f.key === fieldKey);
    if (match) return match;
  }
  return undefined;
}
