import { TextField } from "@/components/ui/TextField";
import { SelectField, TextArea } from "@/features/startups/components/StartupFields";
import { isLongText, labelOf } from "../schema";
import type { FormValues } from "../schema";
import type { ObjectSchema, Values } from "../types";

/** The form of an agent, built from its `inputs_schema`. */
export function SchemaFields({ schema, values, errors, onChange }: { schema: ObjectSchema; values: FormValues; errors: Record<string, string>; onChange: (name: string, value: string | boolean) => void }) {
  return (
    <>
      {Object.entries(schema.properties).map(([name, f]) => {
        const label = `${labelOf(name, f)}${schema.required?.includes(name) || f.type === "boolean" ? "" : " (optional)"}`;
        const id = `input-${name}`;
        const value = values[name] ?? "";
        const error = errors[name];
        if (f.type === "boolean" && !f.enum)
          return (
            <div key={name}>
              <label className="flex min-h-11 items-center gap-2 text-body-md">
                <input type="checkbox" checked={value === true} onChange={(e) => onChange(name, e.target.checked)} className="h-4 w-4 accent-primary" />
                {label}
              </label>
              {f.description && <p className="text-body-sm text-on-surface-muted">{f.description}</p>}
            </div>
          );
        if (f.enum || isLongText(f))
          return (
            <div key={name} className="flex flex-col gap-gutter-xs">
              {f.enum ? (
                <SelectField id={id} label={label} error={error} options={f.enum.map((o) => [String(o), String(o)])} placeholder="Choose one" value={String(value)} onChange={(e) => onChange(name, e.target.value)} />
              ) : (
                <TextArea id={id} label={label} error={error} rows={4} value={String(value)} onChange={(e) => onChange(name, e.target.value)} />
              )}
              {f.description && <p className="text-body-sm text-on-surface-muted">{f.description}</p>}
            </div>
          );
        return <TextField key={name} id={id} label={label} error={error} hint={f.description} inputMode={f.type === "number" || f.type === "integer" ? "decimal" : undefined} value={String(value)} onChange={(e) => onChange(name, e.target.value)} />;
      })}
    </>
  );
}

/** Values of a run with their labels. Everything is shown as plain text: an agent's answer is never trusted as HTML. */
export function ValueList({ schema, values }: { schema: ObjectSchema; values: Values }) {
  return (
    <dl className="flex flex-col gap-gutter-md">
      {Object.entries(values).map(([name, value]) => (
        <div key={name}>
          <dt className="font-label text-label-md text-on-surface-muted">{labelOf(name, schema.properties[name] ?? {})}</dt>
          <dd className="whitespace-pre-wrap break-words text-body-md">{typeof value === "boolean" ? (value ? "Yes" : "No") : String(value)}</dd>
        </div>
      ))}
    </dl>
  );
}

/** What an agent asks for or gives back, for somebody who decides whether to get it. */
export function SchemaSummary({ schema }: { schema: ObjectSchema }) {
  return (
    <ul className="flex flex-col gap-gutter-sm text-body-md">
      {Object.entries(schema.properties).map(([name, f]) => (
        <li key={name}>
          <span className="font-label">{labelOf(name, f)}</span>
          {f.description && <span className="block text-body-sm text-on-surface-muted">{f.description}</span>}
          {f.enum && <span className="text-on-surface-muted"> ({f.enum.join(", ")})</span>}
        </li>
      ))}
    </ul>
  );
}
