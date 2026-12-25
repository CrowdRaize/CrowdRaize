import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { minorToInput, parseUsdToMinor } from "@/features/startups/money";
import { INSTRUMENT_LABEL, TERM_KIND, inputFromTerm, parseTermInput } from "../terms";

type Row = Record<string, string>;
const EMPTY_PHASE: Row = { amount: "", due_date: "" };
const EMPTY_MILESTONE: Row = { title: "", description: "", release_amount: "", due_date: "" };

const selectClass = "min-h-[44px] w-full rounded border border-outline-variant bg-surface-card px-gutter-md text-body-md focus:border-electric-blue focus:outline-none focus:ring-2 focus:ring-electric-blue/20";

function rowsFromValue(kind: "phases" | "milestones", value: unknown): Row[] {
  if (!Array.isArray(value)) return [{ ...(kind === "phases" ? EMPTY_PHASE : EMPTY_MILESTONE) }];
  return value.map((r): Row => {
    const o = r as Record<string, unknown>;
    return kind === "phases"
      ? { amount: minorToInput(Number(o.amount)), due_date: String(o.due_date ?? "") }
      : { title: String(o.title ?? ""), description: String(o.description ?? ""), release_amount: minorToInput(Number(o.release_amount)), due_date: String(o.due_date ?? "") };
  });
}

/** Turns the typed rows into the API value, or the first problem in plain words. */
function rowsToValue(kind: "phases" | "milestones", rows: Row[]): { value: unknown } | { error: string } {
  const out: Record<string, unknown>[] = [];
  for (const [i, r] of rows.entries()) {
    const n = i + 1;
    const due = r.due_date.trim();
    if (!/^\d{4}-\d{2}-\d{2}$/.test(due)) return { error: `Row ${n}: enter the due date as YYYY-MM-DD.` };
    if (kind === "phases") {
      const amount = parseUsdToMinor(r.amount);
      if (amount === null) return { error: `Row ${n}: enter a payment amount in USD.` };
      out.push({ seq: n, amount, due_date: due });
    } else {
      const amount = parseUsdToMinor(r.release_amount);
      if (!r.title.trim()) return { error: `Row ${n}: give the milestone a title.` };
      if (amount === null) return { error: `Row ${n}: enter the release amount in USD.` };
      out.push({ seq: n, title: r.title.trim(), description: r.description.trim(), release_amount: amount, due_date: due });
    }
  }
  return { value: out };
}

function RowsEditor({ kind, rows, setRows }: { kind: "phases" | "milestones"; rows: Row[]; setRows: (r: Row[]) => void }) {
  const set = (i: number, field: string, v: string) => setRows(rows.map((r, j) => (j === i ? { ...r, [field]: v } : r)));
  return (
    <div className="flex flex-col gap-gutter-sm">
      {rows.map((r, i) => (
        <fieldset key={i} className="flex flex-col gap-gutter-sm rounded border border-outline-variant p-gutter-sm">
          <legend className="px-1 font-label text-label-md text-on-surface-muted">{kind === "phases" ? `Payment ${i + 1}` : `Milestone ${i + 1}`}</legend>
          {kind === "milestones" && (
            <>
              <TextField label="Title" value={r.title} maxLength={120} onChange={(e) => set(i, "title", e.target.value)} />
              <TextField label="Description (optional)" value={r.description} maxLength={500} onChange={(e) => set(i, "description", e.target.value)} />
            </>
          )}
          <div className="grid grid-cols-2 gap-gutter-sm">
            <TextField
              label={kind === "phases" ? "Amount (USD)" : "Release amount (USD)"}
              inputMode="decimal"
              value={kind === "phases" ? r.amount : r.release_amount}
              onChange={(e) => set(i, kind === "phases" ? "amount" : "release_amount", e.target.value)}
            />
            <TextField label="Due date" placeholder="YYYY-MM-DD" value={r.due_date} onChange={(e) => set(i, "due_date", e.target.value)} />
          </div>
          {rows.length > 1 && (
            <button type="button" onClick={() => setRows(rows.filter((_, j) => j !== i))} className="inline-flex w-fit items-center gap-1 font-label text-label-md text-error hover:underline">
              <Trash2 className="h-4 w-4" aria-hidden="true" /> Remove row
            </button>
          )}
        </fieldset>
      ))}
      {rows.length < 24 && (
        <button type="button" onClick={() => setRows([...rows, { ...(kind === "phases" ? EMPTY_PHASE : EMPTY_MILESTONE) }])} className="inline-flex w-fit items-center gap-1 font-label text-label-md text-primary hover:underline">
          <Plus className="h-4 w-4" aria-hidden="true" /> Add {kind === "phases" ? "payment" : "milestone"}
        </button>
      )}
    </div>
  );
}

/** One input for any term. `onSubmit` gets the API-ready value; the server still has the final say (`term_invalid`). */
export function TermEditor({
  termKey,
  label,
  initial,
  submitLabel,
  pending,
  serverError,
  onSubmit,
  onCancel,
}: {
  termKey: string;
  label: string;
  initial?: unknown;
  submitLabel: string;
  pending: boolean;
  serverError?: string | null;
  onSubmit: (value: unknown) => void;
  onCancel: () => void;
}) {
  const spec = TERM_KIND[termKey] ?? { kind: "text" as const };
  const [text, setText] = useState(spec.kind === "list" ? (Array.isArray(initial) ? initial.join("\n") : "") : inputFromTerm(spec.kind, initial));
  const [rows, setRows] = useState<Row[]>(spec.kind === "phases" || spec.kind === "milestones" ? rowsFromValue(spec.kind, initial) : []);
  const [problem, setProblem] = useState<string | null>(null);

  function submit() {
    setProblem(null);
    if (spec.kind === "phases" || spec.kind === "milestones") {
      const r = rowsToValue(spec.kind, rows);
      if ("error" in r) return setProblem(r.error);
      return onSubmit(r.value);
    }
    if (spec.kind === "list") {
      const items = text.split("\n").map((s) => s.trim()).filter(Boolean);
      if (items.length === 0 || items.some((s) => s.length > 500)) return setProblem("Enter 1 to 20 items, one per line, each up to 500 characters.");
      return onSubmit(items);
    }
    const value = parseTermInput(spec.kind, text);
    if (value === null) {
      const hints: Record<string, string> = {
        money: "Enter a USD amount such as 500000 or 500,000.00.",
        pct: "Enter a percentage with up to 2 decimals, such as 12.5.",
        int: "Enter a whole number.",
        state: "Enter a US state code such as DE or NY.",
      };
      return setProblem(hints[spec.kind] ?? "Enter a value.");
    }
    onSubmit(value);
  }

  const id = `term-${termKey}`;
  return (
    <form
      className="flex flex-col gap-gutter-sm"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      {(problem || serverError) && <Alert>{problem ?? serverError}</Alert>}
      {spec.kind === "phases" || spec.kind === "milestones" ? (
        <RowsEditor kind={spec.kind} rows={rows} setRows={setRows} />
      ) : spec.kind === "list" ? (
        <div className="flex flex-col gap-gutter-xs">
          <label htmlFor={id} className="font-label text-label-md">
            {label} (one per line)
          </label>
          <textarea id={id} rows={4} value={text} onChange={(e) => setText(e.target.value)} className={`${selectClass} py-gutter-sm`} />
        </div>
      ) : spec.kind === "choice" || spec.kind === "bool" ? (
        <div className="flex flex-col gap-gutter-xs">
          <label htmlFor={id} className="font-label text-label-md">
            {label}
          </label>
          <select id={id} value={text} onChange={(e) => setText(e.target.value)} className={selectClass}>
            <option value="">Choose...</option>
            {spec.kind === "bool"
              ? [["true", "Yes"], ["false", "No"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)
              : Object.entries(spec.options ?? INSTRUMENT_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </div>
      ) : (
        <TextField
          id={id}
          label={label}
          value={text}
          inputMode={spec.kind === "text" || spec.kind === "state" ? "text" : "decimal"}
          maxLength={spec.kind === "text" ? 500 : spec.kind === "state" ? 2 : 30}
          onChange={(e) => setText(e.target.value)}
        />
      )}
      <div className="flex gap-gutter-sm">
        <Button type="submit" className="w-auto" loading={pending} loadingLabel="Saving...">
          {submitLabel}
        </Button>
        <Button type="button" variant="secondary" className="w-auto" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
