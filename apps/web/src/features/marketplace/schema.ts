import type { FieldSchema, ObjectSchema, Values } from "./types";

/** What the form holds: text for everything typed, a real boolean for a checkbox. */
export type FormValues = Record<string, string | boolean>;

const TYPES = ["string", "number", "integer", "boolean"];
const COMMON = ["type", "enum", "title", "description", "default"];

export const labelOf = (name: string, f: FieldSchema) => f.title || name.replace(/[_-]+/g, " ").replace(/^./, (c) => c.toUpperCase());
export const isLongText = (f: FieldSchema) => f.type === "string" && !f.enum && (f.maxLength === undefined || f.maxLength > 200);

export const initialValues = (schema: ObjectSchema): FormValues =>
  Object.fromEntries(Object.entries(schema.properties).map(([name, f]) => [name, f.type === "boolean" && !f.enum ? f.default === true : f.default === undefined ? "" : String(f.default)]));

function readField(f: FieldSchema, raw: string | boolean): { value?: unknown; error?: string } {
  if (typeof raw === "boolean") return { value: raw };
  if (f.enum) return { value: f.enum.find((option) => String(option) === raw) };
  if (f.type === "number" || f.type === "integer") {
    const n = Number(raw);
    if (!Number.isFinite(n)) return { error: "Enter a number." };
    if (f.type === "integer" && !Number.isInteger(n)) return { error: "Enter a whole number." };
    if (f.minimum !== undefined && n < f.minimum) return { error: `Enter ${f.minimum} or more.` };
    if (f.maximum !== undefined && n > f.maximum) return { error: `Enter ${f.maximum} or less.` };
    return { value: n };
  }
  // The server counts characters, not UTF-16 units.
  const length = [...raw].length;
  if (f.minLength !== undefined && length < f.minLength) return { error: `Enter at least ${f.minLength} characters.` };
  if (f.maxLength !== undefined && length > f.maxLength) return { error: `Use at most ${f.maxLength} characters.` };
  return { value: raw };
}

/** Form values to `inputs`. An optional field left empty is not sent. The server checks everything again. */
export function readForm(schema: ObjectSchema, form: FormValues): { inputs: Values; errors: Record<string, string> } {
  const inputs: Values = {};
  const errors: Record<string, string> = {};
  for (const [name, f] of Object.entries(schema.properties)) {
    const raw = form[name] ?? "";
    if (typeof raw === "string" && raw.trim() === "") {
      if (schema.required?.includes(name)) errors[name] = "Fill in this field.";
      continue;
    }
    const { value, error } = readField(f, raw);
    if (error) errors[name] = error;
    else inputs[name] = value;
  }
  return { inputs, errors };
}

const isObject = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);

/** The first problem of a schema the seller types, or null. Covers the common mistakes; the server has the full rules. */
export function schemaProblem(text: string): string | null {
  let schema: unknown;
  try {
    schema = JSON.parse(text);
  } catch {
    return "This is not valid JSON.";
  }
  if (!isObject(schema) || schema.type !== "object") return 'Start with {"type": "object", ...}.';
  const unknown = Object.keys(schema).find((key) => !["type", "title", "description", "properties", "required"].includes(key));
  if (unknown) return `${unknown}: is not supported.`;
  const { properties, required = [] } = schema;
  if (!isObject(properties) || Object.keys(properties).length === 0) return "properties: add at least one field.";
  if (Object.keys(properties).length > 20) return "properties: use at most 20 fields.";
  for (const [name, f] of Object.entries(properties)) {
    const at = `properties.${name}`;
    if (!isObject(f)) return `${at}: must be an object.`;
    if (f.type === undefined && f.enum === undefined) return `${at}: needs a type or an enum.`;
    if (f.type !== undefined && !TYPES.includes(f.type as string)) return `${at}.type: must be one of: ${TYPES.join(", ")}.`;
    const allowed = [...COMMON, ...(f.type === "string" ? ["minLength", "maxLength"] : f.type === "number" || f.type === "integer" ? ["minimum", "maximum"] : [])];
    const extra = Object.keys(f).find((key) => !allowed.includes(key));
    if (extra) return `${at}.${extra}: is not supported.`;
  }
  if (!Array.isArray(required)) return "required: must be a list of field names.";
  const missing = required.find((name) => typeof name !== "string" || !(name in properties));
  return missing === undefined ? null : `required: "${String(missing)}" is not one of the fields.`;
}
