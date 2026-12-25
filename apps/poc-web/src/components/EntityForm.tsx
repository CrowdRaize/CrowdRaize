import { useState, type FormEvent } from "react";
import { AlertCircle } from "lucide-react";
import { RuntimeApiError } from "../api/client";
import type { EntityField, EntitySpec, SandboxRecord } from "../types/spec";
import { getRecordDisplayLabel } from "../utils/format";

interface EntityFormProps {
  entity: EntitySpec;
  fieldsToRender?: EntityField[];
  initialValues?: Partial<SandboxRecord>;
  recordsByEntity: Record<string, SandboxRecord[]>;
  entitiesByKey: Record<string, EntitySpec>;
  submitLabel: string;
  onSubmit: (values: Record<string, unknown>) => Promise<void>;
  onCancel?: () => void;
}

function defaultFieldValue(field: EntityField, initial?: unknown): string | boolean {
  if (initial !== undefined && initial !== null) {
    if (field.type === "boolean") return Boolean(initial);
    return String(initial);
  }
  if (field.type === "boolean") return false;
  if (field.type === "enum" && field.options.length > 0) return field.options[0];
  return "";
}

function coerceFormInput(field: EntityField, raw: string | boolean): unknown {
  if (field.type === "boolean") return Boolean(raw);
  const str = String(raw).trim();
  if (str === "") return field.required ? "" : null;
  if (field.type === "number" || field.type === "money") {
    const num = Number(str);
    return Number.isFinite(num) ? num : str;
  }
  return str;
}

export function EntityForm({
  entity,
  fieldsToRender,
  initialValues,
  recordsByEntity,
  entitiesByKey,
  submitLabel,
  onSubmit,
  onCancel,
}: EntityFormProps) {
  const visibleFields = (fieldsToRender ?? entity.fields).filter((f) => !f.hidden);

  const [values, setValues] = useState<Record<string, string | boolean>>(() => {
    const init: Record<string, string | boolean> = {};
    for (const field of visibleFields) {
      init[field.key] = defaultFieldValue(field, initialValues?.[field.key]);
    }
    return init;
  });
  const [submitting, setSubmitting] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const [bannerError, setBannerError] = useState<string | null>(null);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setFieldErrors({});
    setBannerError(null);

    const payload: Record<string, unknown> = {};
    for (const field of visibleFields) {
      payload[field.key] = coerceFormInput(field, values[field.key] ?? "");
    }

    try {
      await onSubmit(payload);
    } catch (err) {
      if (err instanceof RuntimeApiError) {
        if (err.code === "validation_error" && err.details.fields) {
          setFieldErrors(err.details.fields);
          const nonField = err.details.fields.non_field_errors;
          if (nonField && nonField.length > 0) {
            setBannerError(nonField.join(" "));
          } else {
            setBannerError("Please fix the highlighted fields.");
          }
        } else if (err.code === "flow_failed") {
          const stepInfo =
            err.details.step !== undefined ? ` (step ${err.details.step})` : "";
          setBannerError(
            `${err.details.reason ?? err.message}${stepInfo}`,
          );
        } else {
          setBannerError(err.message);
        }
      } else {
        setBannerError("Unexpected error submitting form.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4" noValidate>
      {bannerError ? (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-md border border-error/30 bg-error-container px-3.5 py-2.5 text-sm text-on-error-container"
        >
          <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" aria-hidden="true" />
          <span>{bannerError}</span>
        </div>
      ) : null}

      {visibleFields.map((field) => {
        const errors = fieldErrors[field.key] ?? [];
        const inputId = `field-${entity.key}-${field.key}`;
        const val = values[field.key];

        return (
          <div key={field.key} className="space-y-1.5">
            {field.type !== "boolean" ? (
              <label
                htmlFor={inputId}
                className="block text-sm font-semibold text-dark-text"
              >
                {field.label}
                {field.required ? (
                  <span className="text-error ml-1" aria-hidden="true">
                    *
                  </span>
                ) : null}
              </label>
            ) : null}

            {field.type === "long_text" ? (
              <textarea
                id={inputId}
                rows={3}
                required={field.required}
                value={String(val ?? "")}
                onChange={(e) =>
                  setValues((prev) => ({ ...prev, [field.key]: e.target.value }))
                }
                className="w-full rounded border border-outline-variant bg-white px-3 py-2 text-sm text-dark-text focus:border-electric-blue focus:outline-none focus:ring-2 focus:ring-electric-blue/20"
              />
            ) : field.type === "boolean" ? (
              <label
                htmlFor={inputId}
                className="inline-flex items-center gap-2.5 text-sm font-semibold text-dark-text cursor-pointer"
              >
                <input
                  id={inputId}
                  type="checkbox"
                  checked={Boolean(val)}
                  onChange={(e) =>
                    setValues((prev) => ({ ...prev, [field.key]: e.target.checked }))
                  }
                  className="h-4 w-4 rounded border-outline-variant text-royal-blue focus:ring-electric-blue"
                />
                <span>{field.label}</span>
              </label>
            ) : field.type === "enum" ? (
              <select
                id={inputId}
                required={field.required}
                value={String(val ?? "")}
                onChange={(e) =>
                  setValues((prev) => ({ ...prev, [field.key]: e.target.value }))
                }
                className="w-full rounded border border-outline-variant bg-white px-3 py-2 text-sm text-dark-text focus:border-electric-blue focus:outline-none focus:ring-2 focus:ring-electric-blue/20"
              >
                {!field.required ? <option value="">— Select —</option> : null}
                {field.options.map((opt) => (
                  <option key={opt} value={opt}>
                    {opt}
                  </option>
                ))}
              </select>
            ) : field.type === "reference" ? (
              <select
                id={inputId}
                required={field.required}
                value={String(val ?? "")}
                onChange={(e) =>
                  setValues((prev) => ({ ...prev, [field.key]: e.target.value }))
                }
                className="w-full rounded border border-outline-variant bg-white px-3 py-2 text-sm text-dark-text focus:border-electric-blue focus:outline-none focus:ring-2 focus:ring-electric-blue/20"
              >
                <option value="">
                  — Select {entitiesByKey[field.ref_entity]?.label ?? field.ref_entity} —
                </option>
                {(recordsByEntity[field.ref_entity] ?? []).map((rec) => (
                  <option key={rec.id} value={rec.id}>
                    {getRecordDisplayLabel(rec, entitiesByKey[field.ref_entity])} ({rec.id})
                  </option>
                ))}
              </select>
            ) : (
              <input
                id={inputId}
                type={
                  field.type === "number" || field.type === "money"
                    ? "number"
                    : field.type === "date"
                      ? "date"
                      : "text"
                }
                step={field.type === "money" || field.type === "number" ? "any" : undefined}
                required={field.required}
                value={String(val ?? "")}
                placeholder={
                  field.type === "image"
                    ? "https://images.unsplash.com/... or file:<uuid>"
                    : undefined
                }
                onChange={(e) =>
                  setValues((prev) => ({ ...prev, [field.key]: e.target.value }))
                }
                className="w-full rounded border border-outline-variant bg-white px-3 py-2 text-sm text-dark-text tabular-nums focus:border-electric-blue focus:outline-none focus:ring-2 focus:ring-electric-blue/20"
              />
            )}

            {errors.length > 0 ? (
              <p className="text-xs font-medium text-error">{errors.join(" ")}</p>
            ) : null}
          </div>
        );
      })}

      <div className="flex items-center justify-end gap-2.5 pt-2">
        {onCancel ? (
          <button
            type="button"
            onClick={onCancel}
            className="rounded border border-outline-variant bg-white px-4 py-2 text-sm font-semibold text-dark-text hover:bg-surface-muted focus:outline-none focus:ring-2 focus:ring-electric-blue"
          >
            Cancel
          </button>
        ) : null}
        <button
          type="submit"
          disabled={submitting}
          style={{ backgroundColor: "var(--poc-accent)" }}
          className="rounded px-4 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-50 focus:outline-none focus:ring-2 focus:ring-electric-blue focus:ring-offset-2"
        >
          {submitting ? "Submitting..." : submitLabel}
        </button>
      </div>
    </form>
  );
}
