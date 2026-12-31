import { useRef, useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TEXT_MIN } from "../constants";
import { milestoneMessage } from "../errors";
import { useSubmitEvidence } from "../hooks";
import type { Milestone } from "../types";
import { ACCEPT, MAX_FILES, checkFile, uploadEvidence } from "../upload";

type Item = { key: number; name: string; id?: string; error?: string };

/** What the founder did, with files. Each file is uploaded and scanned as soon as it is chosen. */
export function EvidenceForm({ contractId, milestone, onClose }: { contractId: string; milestone: Milestone; onClose: () => void }) {
  const [text, setText] = useState("");
  const [files, setFiles] = useState<Item[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const next = useRef(0);
  const submit = useSubmitEvidence(contractId, milestone.id);
  const busy = files.some((f) => !f.id && !f.error);
  const ready = text.trim().length >= TEXT_MIN && !busy && !files.some((f) => f.error);
  const id = `evidence-${milestone.id}`;

  const add = (chosen: File[]) => {
    setNotice(null);
    const room = MAX_FILES - files.length;
    if (chosen.length > room) setNotice(`You can attach up to ${MAX_FILES} files.`);
    for (const file of chosen.slice(0, room)) {
      const key = next.current++;
      const problem = checkFile(file);
      setFiles((old) => [...old, { key, name: file.name, ...(problem ? { error: problem } : {}) }]);
      if (problem) continue;
      const finish = (patch: Partial<Item>) => setFiles((old) => old.map((f) => (f.key === key ? { ...f, ...patch } : f)));
      uploadEvidence(file).then((documentId) => finish({ id: documentId }), (e) => finish({ error: milestoneMessage(e) }));
    }
  };

  return (
    <form
      className="flex flex-col gap-gutter-sm rounded border border-primary/40 bg-surface-card p-gutter-md"
      onSubmit={(e) => {
        e.preventDefault();
        submit.mutate({ text: text.trim(), document_ids: files.flatMap((f) => f.id ?? []) }, { onSuccess: onClose });
      }}
    >
      <label htmlFor={`${id}-text`} className="font-label text-label-md">What did you finish? ({TEXT_MIN} to 5,000 characters)</label>
      <textarea id={`${id}-text`} rows={5} maxLength={5000} value={text} onChange={(e) => setText(e.target.value)} className="rounded border border-outline-variant bg-surface p-gutter-sm text-body-sm" />
      <label htmlFor={`${id}-files`} className="font-label text-label-md">Files (optional). PDF, PNG, JPG, Excel or CSV, up to 10 MB each</label>
      <input
        id={`${id}-files`}
        type="file"
        multiple
        accept={ACCEPT}
        disabled={files.length >= MAX_FILES}
        className="text-body-sm"
        onChange={(e) => {
          add([...(e.target.files ?? [])]);
          e.target.value = ""; // so the same file can be chosen again after an error
        }}
      />
      {notice && <p role="status" className="text-body-sm text-warning">{notice}</p>}
      {files.length > 0 && (
        <ul aria-label="Chosen files" className="flex flex-col gap-1 text-body-sm">
          {files.map((f) => (
            <li key={f.key} className="flex flex-wrap items-center gap-gutter-sm">
              <span className="min-w-0 break-all">{f.name}</span>
              <span role="status" className={f.error ? "text-error" : "text-on-surface-muted"}>{f.error ?? (f.id ? "Ready" : "Uploading and scanning...")}</span>
              <button type="button" aria-label={`Remove ${f.name}`} className="font-label text-label-sm text-primary hover:underline" onClick={() => setFiles((old) => old.filter((x) => x.key !== f.key))}>Remove</button>
            </li>
          ))}
        </ul>
      )}
      {submit.isError && <Alert>{milestoneMessage(submit.error)}</Alert>}
      <div className="flex flex-wrap gap-gutter-sm">
        <Button type="submit" className="w-auto" disabled={!ready} loading={submit.isPending} loadingLabel="Sending...">Send to the investor</Button>
        <Button variant="secondary" className="w-auto" disabled={submit.isPending} onClick={onClose}>Cancel</Button>
      </div>
    </form>
  );
}
