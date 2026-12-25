import { forwardRef, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";
import { inputClass } from "@/components/ui/TextField";
import { cn } from "@/lib/cn";

export const SelectField = forwardRef<HTMLSelectElement, SelectHTMLAttributes<HTMLSelectElement> & { label: string; error?: string; options: Array<[string, string]>; placeholder?: string }>(function SelectField(
  { label, error, options, placeholder, className, id, ...rest },
  ref,
) {
  const sid = id ?? `sel-${label.replace(/\W+/g, "-").toLowerCase()}`;
  return (
    <div className="flex flex-col gap-gutter-xs">
      <label htmlFor={sid} className="font-label text-label-md text-on-surface">
        {label}
      </label>
      <select ref={ref} id={sid} aria-invalid={error ? true : undefined} className={cn(inputClass, error && "border-error", className)} {...rest}>
        {placeholder && <option value="">{placeholder}</option>}
        {options.map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
      {error && <p className="text-body-sm text-error">{error}</p>}
    </div>
  );
});

export const TextArea = forwardRef<HTMLTextAreaElement, TextareaHTMLAttributes<HTMLTextAreaElement> & { label?: string; error?: string }>(function TextArea({ label, error, className, id, ...rest }, ref) {
  const tid = id ?? `ta-${(label ?? "field").replace(/\W+/g, "-").toLowerCase()}`;
  return (
    <div className="flex flex-col gap-gutter-xs">
      {label && (
        <label htmlFor={tid} className="font-label text-label-md text-on-surface">
          {label}
        </label>
      )}
      <textarea ref={ref} id={tid} aria-invalid={error ? true : undefined} className={cn(inputClass, "min-h-[96px] resize-y", error && "border-error", className)} {...rest} />
      {error && <p className="text-body-sm text-error">{error}</p>}
    </div>
  );
});
