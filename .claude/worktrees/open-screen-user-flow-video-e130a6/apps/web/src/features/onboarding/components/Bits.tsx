import { Check, FileUp, Loader2 } from "lucide-react";
import { useId, useRef, type ReactNode } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";

/** Card with a heading, a short explanation and a footer button row. Every step page uses it. */
export function StepFrame({ title, intro, error, children }: { title: string; intro: string; error?: string | null; children: ReactNode }) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className="overflow-hidden rounded-xl border border-outline-variant bg-surface-card shadow-card">
      <div className="space-y-2 border-b border-outline-variant bg-gradient-to-r from-surface to-surface-card px-5 py-6 sm:px-8 sm:py-7">
        <h1 id={headingId} className="font-headline text-display-lg-mobile sm:text-display-lg">{title}</h1>
        <p className="max-w-[60ch] text-body-lg text-on-surface-muted">{intro}</p>
      </div>
      <div className="flex flex-col gap-5 px-5 py-6 sm:gap-6 sm:p-8 [&_input:not([type=file]):not([type=radio]):not([type=checkbox])]:text-body-lg [&_label[for]]:text-label-lg [&_select]:text-body-lg [&_textarea]:text-body-lg">
        {error && <Alert>{error}</Alert>}
        {children}
      </div>
    </section>
  );
}

export const SubmitRow = ({ label, busy, busyLabel = "Saving..." }: { label: string; busy: boolean; busyLabel?: string }) => (
  <div className="flex justify-end border-t border-outline-variant pt-5">
    <Button type="submit" className="sm:w-auto" loading={busy} loadingLabel={busyLabel}>
      {label}
    </Button>
  </div>
);

/** Multi-select pills. `max` blocks a further pick instead of failing on the server. */
export function Chips({ label, options, value, onChange, error, max }: { label: string; options: Array<[string, string]>; value: string[]; onChange: (v: string[]) => void; error?: string; max?: number }) {
  return (
    <fieldset className="flex flex-col gap-gutter-sm">
      <legend className="mb-2 font-label text-label-lg">{label}</legend>
      <div className="flex flex-wrap gap-gutter-sm">
        {options.map(([v, l]) => {
          const on = value.includes(v);
          return (
            <button
              key={v}
              type="button"
              aria-pressed={on}
              disabled={!on && max !== undefined && value.length >= max}
              onClick={() => onChange(on ? value.filter((x) => x !== v) : [...value, v])}
              className={cn("inline-flex min-h-11 items-center gap-1.5 rounded-full border px-3.5 font-label text-label-lg focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:opacity-50", on ? "border-primary bg-primary text-on-primary" : "border-outline-variant bg-surface-card hover:bg-surface-muted")}
            >
              {on && <Check className="h-3.5 w-3.5" aria-hidden="true" />} {l}
            </button>
          );
        })}
      </div>
      {error && <p className="text-body-sm text-error">{error}</p>}
    </fieldset>
  );
}

export type FileState = { file: File | null; busy: boolean; done: boolean; error: string | null };

/** One file picker with its own status line: chosen, uploading/scanning, ready or failed. */
export function FileField({ label, hint, state, onPick, accept, disabled }: { label: string; hint: string; state: FileState; onPick: (f: File) => void; accept: string; disabled?: boolean }) {
  const id = useId();
  const ref = useRef<HTMLInputElement>(null);
  return (
    <div className="flex min-w-0 flex-col gap-2 rounded-md border border-outline-variant bg-surface p-4">
      <label htmlFor={id} className="font-label text-label-lg">
        {label}
      </label>
      <p className="text-body-sm text-on-surface-muted">{hint}</p>
      <div className="mt-auto flex min-w-0 flex-wrap items-center gap-gutter-sm pt-1">
        <input
          ref={ref}
          id={id}
          tabIndex={-1}
          type="file"
          accept={accept}
          disabled={disabled || state.busy}
          className="sr-only"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) onPick(f);
            e.target.value = "";
          }}
        />
        <Button type="button" variant="secondary" className="w-auto px-3" aria-label={state.file ? `Choose a different file for ${label}` : `Choose file for ${label}`} disabled={disabled || state.busy} onClick={() => ref.current?.click()}>
          <span className="inline-flex items-center gap-2"><FileUp className="h-4 w-4" aria-hidden="true" /> {state.file ? "Choose a different file" : "Choose file"}</span>
        </Button>
        {state.file && <span className="truncate text-body-sm">{state.file.name}</span>}
        {state.busy && (
          <span role="status" className="flex items-center gap-1.5 text-body-sm text-on-surface-muted">
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> Uploading and scanning...
          </span>
        )}
        {state.done && !state.busy && (
          <span className="flex items-center gap-1 text-body-sm text-success">
            <Check className="h-4 w-4" aria-hidden="true" /> Ready
          </span>
        )}
      </div>
      {state.error && <p role="alert" className="text-body-sm text-error">{state.error}</p>}
    </div>
  );
}
