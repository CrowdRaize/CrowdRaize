import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { SelectField, TextArea } from "@/features/startups/components/StartupFields";
import { CATEGORY_LABEL, DELIVERY_LABEL, EDITABLE, LIMITS, TOOL_LABEL } from "../constants";
import { marketMessage } from "../errors";
import { useSaveListing } from "../hooks";
import { readDraft, toDraft } from "../listingForm";
import type { Draft } from "../listingForm";
import { initialValues, schemaProblem } from "../schema";
import type { ObjectSchema, SellerListing, Tool } from "../types";
import { Panel } from "./Bits";
import { SchemaFields } from "./Fields";
import { UploadField } from "./UploadField";

function SchemaEditor({ label, hint, value, error, preview, onChange }: { label: string; hint: string; value: string; error?: string; preview?: boolean; onChange: (v: string) => void }) {
  const schema = preview && value.trim() && !schemaProblem(value) ? (JSON.parse(value) as ObjectSchema) : null;
  return (
    <div className="flex min-w-0 flex-col gap-gutter-sm">
      <TextArea label={label} error={error} rows={12} spellCheck={false} className="font-mono text-mono-md" value={value} onChange={(e) => onChange(e.target.value)} />
      <p className="text-body-sm text-on-surface-muted">{hint}</p>
      {schema && (
        <details>
          <summary className="w-fit cursor-pointer font-label text-label-md text-primary">See the form buyers get</summary>
          {/* A picture of the form, not a form: nothing in it can be reached or sent. */}
          <div inert className="mt-gutter-sm flex flex-col gap-gutter-md rounded bg-surface-muted p-gutter-md"><SchemaFields schema={schema} values={initialValues(schema)} errors={{}} onChange={() => undefined} /></div>
        </details>
      )}
    </div>
  );
}

/**
 * The seller's working copy. Mount it again (`key`) when the status changes. It keeps the listing it was opened with, so
 * a change made elsewhere leads to a version conflict and is not overwritten.
 */
export function ListingEditor({ listing, onSaved, onDirty }: { listing?: SellerListing; onSaved: (l: SellerListing) => void; onDirty?: (dirty: boolean) => void }) {
  const [base, setBase] = useState(listing);
  const [d, setDraft] = useState(() => toDraft(listing));
  const [tried, setTried] = useState(false);
  const save = useSaveListing();
  const locked = Boolean(base && !EDITABLE.includes(base.status));
  const { body, errors: found } = readDraft(d);
  // A function is used after an upload: the seller may have typed on while the file was sent.
  const change = (next: Partial<Draft> | ((now: Draft) => Partial<Draft>)) => {
    setDraft((now) => ({ ...now, ...(typeof next === "function" ? next(now) : next) }));
    save.reset();
    onDirty?.(true);
  };
  // Schema mistakes show while typing; the rest only after the first try to save.
  const errors = tried ? found : { inputs: found.inputs, outputs: found.outputs };
  const hosted = d.delivery === "hosted";
  const setHosted = (next: Partial<Draft["hosted"]>) => change({ hosted: { ...d.hosted, ...next } });
  const setSample = (i: number, next: Partial<Draft["samples"][number]> | null) => change((now) => ({ samples: now.samples.flatMap((s, n) => (n !== i ? [s] : next ? [{ ...s, ...next }] : [])) }));
  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        setTried(true);
        if (Object.keys(found).length) return;
        save.mutate(
          { current: base, body },
          {
            onSuccess: (saved) => {
              setBase(saved);
              setDraft(toDraft(saved));
              onDirty?.(false);
              onSaved(saved);
            },
          },
        );
      }}
    >
      <fieldset disabled={locked} className="flex min-w-0 flex-col gap-gutter-lg">
        <legend className="sr-only">Listing</legend>
        <Panel title="About the agent">
          <TextField label="Name" maxLength={LIMITS.title} value={d.title} error={errors.title} onChange={(e) => change({ title: e.target.value })} />
          <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-2">
            <SelectField label="Category" options={Object.entries(CATEGORY_LABEL)} value={d.category} onChange={(e) => change({ category: e.target.value as Draft["category"] })} />
            <SelectField label="How buyers use it" options={Object.entries(DELIVERY_LABEL)} value={d.delivery} onChange={(e) => change({ delivery: e.target.value as Draft["delivery"] })} />
          </div>
          <TextArea label="Description" rows={8} maxLength={LIMITS.description} value={d.description} onChange={(e) => change({ description: e.target.value })} />
        </Panel>
        <Panel title="Price">
          <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-2">
            <TextField label="One-time price in US dollars" inputMode="decimal" value={d.price} error={errors.price} hint="0 is free." onChange={(e) => change({ price: e.target.value })} />
            {hosted && <TextField label="Price per run in US dollars" inputMode="decimal" value={d.fee} error={errors.fee} hint="0 is free. Buyers pay only for runs that succeed." onChange={(e) => change({ fee: e.target.value })} />}
          </div>
          <p className="text-body-sm text-on-surface-muted">CrowdRaise keeps 10% of each sale and run.</p>
        </Panel>
        {hosted ? (
          <Panel title="How it works">
            <TextArea label="Instructions for the AI" rows={10} maxLength={LIMITS.prompt} error={errors.prompt} value={d.hosted.system_prompt} onChange={(e) => setHosted({ system_prompt: e.target.value })} />
            <p className="text-body-sm text-on-surface-muted">Buyers never see these. Only you and the CrowdRaise reviewers do.</p>
            <fieldset>
              <legend className="font-label text-label-md">What it may do</legend>
              <div className="grid grid-cols-1 sm:grid-cols-2">
                {(Object.entries(TOOL_LABEL) as [Tool, string][]).map(([tool, label]) => (
                  <label key={tool} className="flex min-h-11 items-center gap-2 text-body-md">
                    <input type="checkbox" className="h-4 w-4 accent-primary" checked={d.hosted.tools.includes(tool)} onChange={(e) => setHosted({ tools: e.target.checked ? [...d.hosted.tools, tool] : d.hosted.tools.filter((t) => t !== tool) })} />
                    {label}
                  </label>
                ))}
              </div>
            </fieldset>
            <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-2">
              <SelectField label="AI model" options={[["standard", "Standard: better answers"], ["fast", "Fast: quicker answers"]]} value={d.hosted.model} onChange={(e) => setHosted({ model: e.target.value as "standard" | "fast" })} />
              <TextField label="Longest answer, in tokens" inputMode="numeric" value={d.hosted.tokens} error={errors.tokens} hint="A token is about three quarters of a word." onChange={(e) => setHosted({ tokens: e.target.value })} />
            </div>
          </Panel>
        ) : (
          <Panel title="Package">
            <p className="text-body-md">{d.upload ? `${d.upload.filename}, ready to save` : base?.package ? base.package.filename : "No file yet."}</p>
            <UploadField kind="agent_package" label={d.upload || base?.package ? "Replace the file" : "Agent file"} onDone={(id, filename) => change({ upload: { id, filename } })} />
          </Panel>
        )}
        <Panel title="Fields">
          <div className="grid grid-cols-1 gap-gutter-lg xl:grid-cols-2">
            <SchemaEditor label="What buyers fill in (JSON Schema)" hint="Up to 20 text, number, yes/no or choice fields." preview={hosted} value={d.inputs} error={errors.inputs} onChange={(inputs) => change({ inputs })} />
            <SchemaEditor label="What they get back (JSON Schema)" hint="The same kinds of fields." value={d.outputs} error={errors.outputs} onChange={(outputs) => change({ outputs })} />
          </div>
        </Panel>
        <Panel title="Sample results">
          <p className="text-body-sm text-on-surface-muted">Show buyers what your agent makes: text, an image or both. Up to {LIMITS.samples}.</p>
          {d.samples.map((s, i) => (
            <div key={i} className="flex flex-col gap-gutter-sm border-t border-outline-variant pt-gutter-md">
              <TextArea id={`sample-${i}`} label={`Sample ${i + 1}`} maxLength={LIMITS.sample} value={s.text ?? ""} onChange={(e) => setSample(i, { text: e.target.value })} />
              {s.image_document && <p className="text-body-sm">An image is attached.</p>}
              <UploadField kind="other" label={`${s.image_document ? "Replace" : "Add"} the image of sample ${i + 1}`} onDone={(image_document) => setSample(i, { image_document })} />
              <Button variant="secondary" className="w-auto self-start" onClick={() => setSample(i, null)}>Remove sample {i + 1}</Button>
            </div>
          ))}
          {d.samples.length < LIMITS.samples && <Button variant="secondary" className="w-auto self-start" onClick={() => change({ samples: [...d.samples, {}] })}>Add a sample</Button>}
        </Panel>
        {tried && Object.keys(found).length > 0 && <Alert>Some fields need a change. Look for the red text above.</Alert>}
        {save.isError && <Alert>{marketMessage(save.error)}</Alert>}
        {save.isSuccess && <Alert tone="success">Saved.</Alert>}
        {!locked && <Button type="submit" className="w-auto self-start" loading={save.isPending} loadingLabel="Saving...">{base ? "Save changes" : "Save draft"}</Button>}
      </fieldset>
    </form>
  );
}
