import { type InputHTMLAttributes, type ReactNode, forwardRef, useId } from "react";
import { cn } from "@/lib/cn";

export type TextFieldProps = InputHTMLAttributes<HTMLInputElement> & {
  label: string;
  error?: string;
  hint?: ReactNode;
  icon?: ReactNode;
  trailing?: ReactNode;
  mono?: boolean;
};

export const inputClass =
  "w-full min-h-[44px] rounded border border-outline-variant bg-surface-card px-gutter-md py-gutter-sm text-body-md text-on-surface placeholder:text-on-surface-muted/60 transition-colors duration-state-change focus:border-electric-blue focus:outline-none focus:ring-2 focus:ring-electric-blue/20 disabled:bg-surface-muted";

export const TextField = forwardRef<HTMLInputElement, TextFieldProps>(function TextField(
  { label, error, hint, icon, trailing, mono, className, id, ...rest },
  ref,
) {
  const auto = useId();
  const inputId = id ?? auto;
  const describedBy = error ? `${inputId}-error` : hint ? `${inputId}-hint` : undefined;
  return (
    <div className="flex flex-col gap-gutter-xs">
      <label htmlFor={inputId} className="font-label text-label-md text-on-surface">
        {label}
      </label>
      <div className="relative flex items-center">
        {icon && <span className="pointer-events-none absolute left-3 text-on-surface-muted">{icon}</span>}
        <input
          ref={ref}
          id={inputId}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          className={cn(
            inputClass,
            icon && "pl-10",
            trailing && "pr-11",
            mono && "font-mono text-mono-md",
            error && "border-error bg-error-container/30 focus:border-error focus:ring-error/20",
            className,
          )}
          {...rest}
        />
        {trailing && <span className="absolute right-2 flex">{trailing}</span>}
      </div>
      {error ? (
        <p id={`${inputId}-error`} className="text-body-sm text-error">
          {error}
        </p>
      ) : hint ? (
        <p id={`${inputId}-hint`} className="text-body-sm text-on-surface-muted">
          {hint}
        </p>
      ) : null}
    </div>
  );
});
