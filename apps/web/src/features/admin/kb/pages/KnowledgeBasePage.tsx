import { type FormEvent, useRef, useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { formatWhen } from "@/features/platform/format";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { SelectField } from "@/features/startups/components/StartupFields";
import { ApiError } from "@/lib/api";
import { useAuthStore } from "@/stores/auth";
import { useAddDocument, useDocuments, useRemoveDocument } from "../hooks";
import { TOPIC_LABEL, type KbTopic, type KnowledgeDoc } from "../types";
import { ACCEPT, checkFile, uploadSource } from "../upload";

const TOPICS = Object.entries(TOPIC_LABEL);
const STATUS: Record<KnowledgeDoc["status"], { label: string; tone: string }> = {
  pending: { label: "Indexing", tone: "bg-surface-muted text-on-surface-muted" },
  indexed: { label: "In use", tone: "bg-success-container text-on-success-container" },
  failed: { label: "Failed", tone: "bg-error-container text-on-error-container" },
};
const FAILURE: Record<NonNullable<KnowledgeDoc["failure_code"]>, string> = {
  extraction_failed: "The text could not be read. The file may be damaged or password-protected.",
  empty_text: "There is too little text. Scanned pages without a text layer do not work.",
  text_too_large: "The text is too long. Split it into smaller documents.",
  index_failed: "Indexing failed. Remove the document and add it again.",
};
const MIN_REASON = 5;

function message(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.code === "validation_error") return Object.values(e.fieldErrors).flat()[0] ?? e.message;
    return e.code === "network_error" || e.status < 500 || e.code === "provider_unavailable" ? e.message : "Something went wrong on our side. Try again.";
  }
  return e instanceof Error ? e.message : "Something went wrong. Try again."; // upload and scan errors are written for people
}

function AddForm({ onClose, onAdded }: { onClose: () => void; onAdded: (title: string) => void }) {
  const add = useAddDocument();
  const [file, setFile] = useState<File | null>(null);
  const [form, setForm] = useState({ title: "", source: "", topic: "", reason: "" });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const uploaded = useRef<{ file: File; id: string } | null>(null); // a retry does not upload the same file again
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: e.target.value }));

  async function submit(e: FormEvent) {
    e.preventDefault();
    const v = { title: form.title.trim(), source: form.source.trim(), reason: form.reason.trim() };
    const found: Record<string, string> = {};
    const fileError = file ? checkFile(file) : "Choose a file.";
    if (fileError) found.file = fileError;
    if (v.title.length < 2) found.title = "Enter a title of at least 2 characters.";
    if (!v.source) found.source = "Say where this comes from.";
    if (!form.topic) found.topic = "Choose a topic.";
    if (v.reason.length < MIN_REASON) found.reason = "Enter a reason of at least 5 characters.";
    setErrors(found);
    setFailure(null);
    if (!file || Object.keys(found).length) return;
    try {
      if (uploaded.current?.file !== file) {
        setBusy("Uploading and scanning...");
        uploaded.current = { file, id: await uploadSource(file) };
      }
      setBusy("Adding...");
      await add.mutateAsync({ ...v, document_id: uploaded.current.id, topic: form.topic as KbTopic });
      onAdded(v.title);
    } catch (err) {
      setFailure(message(err));
    } finally {
      setBusy(null);
    }
  }

  return (
    <form onSubmit={submit} noValidate aria-label="Add a document" className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
      <h2 className="font-headline text-headline-sm">Add a document</h2>
      <div className="grid grid-cols-1 gap-gutter-md md:grid-cols-2">
        <TextField label="File" type="file" accept={ACCEPT} hint="PDF, Word (.docx), Markdown or text, up to 20 MB" error={errors.file} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        <TextField label="Title" value={form.title} maxLength={200} error={errors.title} onChange={set("title")} />
        <TextField label="Source" value={form.source} maxLength={500} hint="A publication, author or web address" error={errors.source} onChange={set("source")} />
        <SelectField label="Topic" value={form.topic} placeholder="Choose a topic" options={TOPICS} error={errors.topic} onChange={set("topic")} />
        <TextField label="Reason" value={form.reason} maxLength={500} hint="Kept in the audit log. Leave out personal details." error={errors.reason} onChange={set("reason")} />
      </div>
      {failure && <Alert>{failure}</Alert>}
      <div className="flex flex-wrap gap-gutter-sm">
        <Button type="submit" className="w-auto" loading={busy !== null} loadingLabel={busy ?? undefined}>
          Add document
        </Button>
        <Button variant="secondary" className="w-auto" disabled={busy !== null} onClick={onClose}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function RemoveForm({ doc, onClose, onRemoved }: { doc: KnowledgeDoc; onClose: () => void; onRemoved: (title: string) => void }) {
  const remove = useRemoveDocument();
  const [reason, setReason] = useState("");
  return (
    <form
      aria-label={`Remove ${doc.title}`}
      className="flex flex-col gap-gutter-sm rounded bg-surface p-gutter-md"
      onSubmit={(e) => {
        e.preventDefault();
        remove.mutate({ id: doc.id, reason: reason.trim() }, { onSuccess: () => onRemoved(doc.title) });
      }}
    >
      <p className="text-body-md">The mentor and the advisor stop using this document at once, and its file is deleted. This cannot be undone.</p>
      <TextField label="Reason for removing" value={reason} maxLength={500} hint="At least 5 characters. Kept in the audit log." autoFocus onChange={(e) => setReason(e.target.value)} />
      {remove.isError && <Alert>{message(remove.error)}</Alert>}
      <div className="flex flex-wrap gap-gutter-sm">
        <Button type="submit" className="w-auto bg-error hover:bg-on-error-container" disabled={reason.trim().length < MIN_REASON} loading={remove.isPending} loadingLabel="Removing...">
          Remove document
        </Button>
        <Button variant="secondary" className="w-auto" disabled={remove.isPending} onClick={onClose}>
          Keep it
        </Button>
      </div>
    </form>
  );
}

/** `/admin/kb`: the documents every founder's mentor and advisor can draw on. */
export function KnowledgeBasePage() {
  const admin = useAuthStore((s) => s.me?.admin);
  const allowed = !!admin && (admin.is_super_admin || admin.permissions.includes("monitoring"));
  const [status, setStatus] = useState("");
  const [topic, setTopic] = useState("");
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const q = useDocuments(status, topic, allowed);

  if (!allowed) {
    return (
      <Alert title="Monitoring permission required">
        Your admin account does not include the <code className="font-mono">monitoring</code> permission needed to manage the knowledge base.
      </Alert>
    );
  }
  const docs = q.data?.pages.flatMap((p) => p.results) ?? [];

  return (
    <div className="flex flex-col gap-gutter-lg">
      <div className="flex flex-wrap items-center justify-between gap-gutter-md">
        <div>
          <h1 className="font-headline text-headline-md">Knowledge base</h1>
          <p className="max-w-[70ch] text-body-md text-on-surface-muted">Documents that every founder's AI mentor and advisor can draw on.</p>
        </div>
        {!adding && (
          <Button
            className="w-auto"
            onClick={() => {
              setAdding(true);
              setNotice(null);
            }}
          >
            Add document
          </Button>
        )}
      </div>

      {notice && <Alert tone="success">{notice}</Alert>}
      {adding && (
        <AddForm
          onClose={() => setAdding(false)}
          onAdded={(title) => {
            setAdding(false);
            setNotice(`"${title}" was added. It is used in answers once indexing finishes.`);
          }}
        />
      )}

      <div className="grid max-w-[520px] grid-cols-1 gap-gutter-md sm:grid-cols-2">
        <SelectField label="Show status" value={status} placeholder="All statuses" options={Object.entries(STATUS).map(([key, v]) => [key, v.label])} onChange={(e) => setStatus(e.target.value)} />
        <SelectField label="Show topic" value={topic} placeholder="All topics" options={TOPICS} onChange={(e) => setTopic(e.target.value)} />
      </div>

      {q.isPending ? (
        <Loading label="Loading documents..." />
      ) : q.isError && !q.data ? (
        <LoadError error={q.error} onRetry={() => q.refetch()} what="The knowledge base" />
      ) : docs.length === 0 ? (
        <p className="text-body-md text-on-surface-muted">{status || topic ? "No documents match these filters." : "No documents yet. Add one, or load the starter set with `make seed-kb`."}</p>
      ) : (
        <ul className="divide-y divide-outline-variant rounded-md border border-outline-variant bg-surface-card shadow-card">
          {docs.map((d) => (
            <li key={d.id} className="flex flex-col gap-gutter-sm p-gutter-md">
              <div className="flex flex-wrap items-start justify-between gap-gutter-sm">
                <div className="min-w-0 flex-1 basis-64">
                  <h2 className="break-words font-title text-title-md">{d.title}</h2>
                  <p className="break-words text-body-sm text-on-surface-muted">{d.source}</p>
                  <p className="text-body-sm tabular-nums text-on-surface-muted">
                    {TOPIC_LABEL[d.topic]} · {d.curated ? "Starter set" : `Added by ${d.created_by?.full_name ?? "a former admin"}`} · {formatWhen(d.created_at)}
                    {d.status === "indexed" && ` · ${d.chunk_count} section${d.chunk_count === 1 ? "" : "s"}`}
                  </p>
                  {d.failure_code && <p className="text-body-sm text-error">{FAILURE[d.failure_code]}</p>}
                </div>
                <span className={`rounded-full px-2.5 py-0.5 font-label text-label-sm ${STATUS[d.status].tone}`}>{STATUS[d.status].label}</span>
                {removing !== d.id && (
                  <Button variant="secondary" className="min-h-9 w-auto px-3 py-1" aria-label={`Remove ${d.title}`} onClick={() => setRemoving(d.id)}>
                    Remove
                  </Button>
                )}
              </div>
              {removing === d.id && (
                <RemoveForm
                  doc={d}
                  onClose={() => setRemoving(null)}
                  onRemoved={(title) => {
                    setRemoving(null);
                    setNotice(`"${title}" was removed.`);
                  }}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {q.hasNextPage && (
        <Button variant="secondary" className="mx-auto w-auto" loading={q.isFetchingNextPage} loadingLabel="Loading..." onClick={() => q.fetchNextPage()}>
          Load more
        </Button>
      )}
    </div>
  );
}
