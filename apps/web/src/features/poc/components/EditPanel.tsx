import { type FormEvent, useState } from "react";
import { Sparkles } from "lucide-react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { formatDate } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { pocMessage } from "../errors";
import { useChatEdit, useDecideChatEdit, useVersion, useVisualEdit } from "../hooks";
import type { ChatPreview, PatchOp, PocSite } from "../types";

const COLORS = [["primary", "Main colour"], ["secondary", "Second colour"], ["background", "Background"], ["text", "Text"]] as const;
const HEX = /^#[0-9a-fA-F]{6}$/;

/** Quick brand edits (name, tagline, colours) as allow-listed visual patches against the latest version. */
function BrandForm({ startupId, poc, base }: { startupId: string; poc: PocSite; base: number }) {
  const detail = useVersion(poc.poc_id, base);
  const edit = useVisualEdit(startupId, poc.poc_id);
  const [draft, setDraft] = useState<Record<string, string> | null>(null);
  const [saved, setSaved] = useState(false);
  if (detail.isPending) return <Loading label="Loading your demo..." />;
  const b = detail.data?.spec.branding ?? {};
  const current: Record<string, string> = { product_name: b.product_name ?? "", tagline: b.tagline ?? "", ...(b.colors ?? {}) };
  const values = { ...current, ...(draft ?? {}) };
  const set = (key: string, v: string) => { setSaved(false); setDraft({ ...(draft ?? {}), [key]: v }); };

  function submit(e: FormEvent) {
    e.preventDefault();
    const patch: PatchOp[] = [];
    for (const key of ["product_name", "tagline"]) if (values[key] !== current[key]) patch.push({ op: "replace", path: `/branding/${key}`, value: values[key] });
    for (const [key] of COLORS) if (values[key] !== current[key] && HEX.test(values[key] ?? "")) patch.push({ op: "replace", path: `/branding/colors/${key}`, value: values[key] });
    if (patch.length === 0) return;
    edit.mutate({ base, patch }, { onSuccess: () => { setDraft(null); setSaved(true); } });
  }
  const dirty = draft !== null && Object.keys(draft).some((k) => draft[k] !== current[k]);

  return (
    <form onSubmit={submit} aria-label="Brand edits" className="flex flex-col gap-gutter-md">
      <h3 className="font-label text-label-lg">Name and colours</h3>
      {edit.isError && <Alert>{pocMessage(edit.error)}</Alert>}
      {saved && <Alert tone="success">Saved as a new version.</Alert>}
      <div className="grid grid-cols-1 gap-gutter-md sm:grid-cols-2">
        <TextField label="Product name" value={values.product_name ?? ""} maxLength={60} onChange={(e) => set("product_name", e.target.value)} />
        <TextField label="Tagline" value={values.tagline ?? ""} maxLength={140} onChange={(e) => set("tagline", e.target.value)} />
      </div>
      <div className="grid grid-cols-2 gap-gutter-md sm:grid-cols-4">
        {COLORS.map(([key, label]) => (
          <label key={key} className="flex flex-col gap-gutter-xs font-label text-label-md">
            {label}
            <input type="color" value={HEX.test(values[key] ?? "") ? values[key] : "#000000"} onChange={(e) => set(key, e.target.value)} className="h-10 w-full cursor-pointer rounded border border-outline-variant bg-surface-card p-1" />
          </label>
        ))}
      </div>
      <Button type="submit" className="w-auto self-start" disabled={!dirty} loading={edit.isPending} loadingLabel="Saving...">Save changes</Button>
    </form>
  );
}

/** Ask the AI for a change in words. It only proposes a patch: nothing changes until the founder accepts the previewed result. */
function ChatForm({ startupId, poc, base }: { startupId: string; poc: PocSite; base: number }) {
  const chat = useChatEdit(poc.poc_id);
  const { accept, reject } = useDecideChatEdit(startupId, poc.poc_id);
  const [text, setText] = useState("");
  const [preview, setPreview] = useState<ChatPreview | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const used = poc.usage?.ai_edits_used;
  const limit = poc.usage?.ai_edits_limit;
  const error = [chat, accept, reject].find((m) => m.isError)?.error;

  function ask(e: FormEvent) {
    e.preventDefault();
    setDone(null);
    chat.mutate({ base, instruction: text.trim() }, { onSuccess: (p) => setPreview(p) });
  }

  return (
    <div className="flex flex-col gap-gutter-md">
      <div>
        <h3 className="flex items-center gap-2 font-label text-label-lg"><Sparkles className="h-4 w-4" aria-hidden="true" />Ask AI for a change</h3>
        <p className="text-body-sm text-on-surface-muted">Describe what to change. You see a preview first and nothing is applied until you accept.{used !== undefined && limit !== undefined && ` ${used} of ${limit} AI edits used this month.`}</p>
      </div>
      {error !== undefined && <Alert>{pocMessage(error)}</Alert>}
      {done && <Alert tone="success">{done}</Alert>}
      {preview ? (
        <div className="flex flex-col gap-gutter-sm rounded border border-primary/30 bg-primary-container p-gutter-md text-on-primary-container" role="region" aria-label="Proposed change">
          <p className="font-label text-label-lg">Proposed change</p>
          <p className="text-body-md">{preview.summary}</p>
          <p className="text-body-sm">{preview.patch.length} change{preview.patch.length === 1 ? "" : "s"}. Preview expires {formatDate(preview.expires_at)}. <a href={preview.preview_url} target="_blank" rel="noopener noreferrer" className="font-label text-label-lg underline">See it in the preview</a></p>
          <div className="flex gap-gutter-sm">
            <Button className="w-auto" loading={accept.isPending} loadingLabel="Applying..." onClick={() => accept.mutate(preview.preview_id, { onSuccess: () => { setPreview(null); setText(""); setDone("The change was applied as a new version."); } })}>Accept change</Button>
            <Button variant="secondary" className="w-auto" loading={reject.isPending} loadingLabel="Discarding..." onClick={() => reject.mutate(preview.preview_id, { onSuccess: () => setPreview(null) })}>Discard</Button>
          </div>
        </div>
      ) : (
        <form onSubmit={ask} className="flex flex-col gap-gutter-sm">
          <label htmlFor="poc-instruction" className="font-label text-label-md">What should change?</label>
          <textarea id="poc-instruction" rows={3} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} placeholder="For example: rename the dashboard page to Overview and make the main colour darker" className="rounded border border-outline-variant bg-surface-card p-gutter-sm text-body-md" />
          <Button type="submit" className="w-auto self-start" disabled={text.trim().length === 0} loading={chat.isPending} loadingLabel="Thinking..." >Preview the change</Button>
        </form>
      )}
    </div>
  );
}

export function EditPanel({ startupId, poc }: { startupId: string; poc: PocSite }) {
  const base = poc.latest_version;
  if (!base) return null;
  return (
    <section aria-labelledby="h-edit" className="flex flex-col gap-gutter-lg rounded-md border border-outline-variant bg-surface-card p-gutter-lg">
      <div>
        <h2 id="h-edit" className="font-headline text-headline-sm">Edit your demo</h2>
        <p className="text-body-sm text-on-surface-muted">Each save creates a new version of version {base}.</p>
      </div>
      <BrandForm key={base} startupId={startupId} poc={poc} base={base} />
      <div className="border-t border-outline-variant pt-gutter-lg"><ChatForm key={`c${base}`} startupId={startupId} poc={poc} base={base} /></div>
    </section>
  );
}
