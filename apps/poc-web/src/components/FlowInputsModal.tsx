import { useState, type FormEvent } from "react";
import { X } from "lucide-react";
import type { FlowSpec, PocSpec, SandboxRecord } from "../types/spec";
import { findEntityField } from "../utils/format";

interface FlowInputsModalProps {
  flow: FlowSpec;
  inputKeys: string[];
  spec: PocSpec;
  contextRecord?: SandboxRecord;
  onSubmit: (inputs: Record<string, unknown>) => Promise<void>;
  onClose: () => void;
}

export function FlowInputsModal({
  flow,
  inputKeys,
  spec,
  contextRecord,
  onSubmit,
  onClose,
}: FlowInputsModalProps) {
  const [values, setValues] = useState<Record<string, string>>(() => {
    const init: Record<string, string> = {};
    for (const key of inputKeys) {
      if (contextRecord && contextRecord[key] !== undefined && contextRecord[key] !== null) {
        init[key] = String(contextRecord[key]);
      } else if (
        key === "amount" &&
        contextRecord &&
        contextRecord.price !== undefined &&
        contextRecord.price !== null
      ) {
        init[key] = String(contextRecord.price);
      } else {
        const field = findEntityField(spec, key);
        if (field?.type === "money" || field?.type === "number") {
          init[key] = "0";
        } else {
          init[key] = "";
        }
      }
    }
    return init;
  });
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      const inputs: Record<string, unknown> = {};
      for (const key of inputKeys) {
        const field = findEntityField(spec, key);
        const raw = values[key] ?? "";
        if (field?.type === "money" || field?.type === "number" || key === "amount") {
          const num = Number(raw);
          inputs[key] = Number.isFinite(num) ? num : raw;
        } else {
          inputs[key] = raw;
        }
      }
      await onSubmit(inputs);
      onClose();
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-deep-navy/40 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="flow-modal-title"
    >
      <div className="w-full max-w-md rounded-md border border-outline-variant bg-white p-6 shadow-drawer">
        <div className="flex items-center justify-between mb-4">
          <h3 id="flow-modal-title" className="text-lg font-bold text-deep-navy">
            {flow.label}
          </h3>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            className="rounded p-1 text-on-surface-muted hover:bg-surface-muted focus:outline-none focus:ring-2 focus:ring-electric-blue"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
        <form onSubmit={handleSubmit} className="space-y-4">
          {inputKeys.map((key) => {
            const field = findEntityField(spec, key);
            const isNum =
              field?.type === "money" || field?.type === "number" || key === "amount";
            return (
              <div key={key} className="space-y-1.5">
                <label
                  htmlFor={`flow-input-${key}`}
                  className="block text-sm font-semibold text-dark-text"
                >
                  {field?.label ?? key}
                </label>
                <input
                  id={`flow-input-${key}`}
                  type={isNum ? "number" : "text"}
                  step={isNum ? "any" : undefined}
                  required
                  value={values[key] ?? ""}
                  onChange={(e) =>
                    setValues((prev) => ({ ...prev, [key]: e.target.value }))
                  }
                  className="w-full rounded border border-outline-variant px-3 py-2 text-sm text-dark-text tabular-nums focus:border-electric-blue focus:outline-none focus:ring-2 focus:ring-electric-blue/20"
                />
              </div>
            );
          })}
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded border border-outline-variant bg-white px-4 py-2 text-sm font-semibold text-dark-text hover:bg-surface-muted"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              style={{ backgroundColor: "var(--poc-accent)" }}
              className="rounded px-4 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-50"
            >
              {submitting ? "Running..." : `Run ${flow.label}`}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
