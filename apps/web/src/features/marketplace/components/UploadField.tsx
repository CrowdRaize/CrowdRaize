import { useState } from "react";
import { acceptOf, ruleOf, upload } from "../upload";
import type { UploadKind } from "../upload";

/** One file: uploads it at once and hands over its document id after the security scan. */
export function UploadField({ kind, label, onDone }: { kind: UploadKind; label: string; onDone: (id: string, filename: string) => void }) {
  const [state, setState] = useState<{ busy?: boolean; error?: string }>({});
  const id = `upload-${kind}-${label.replace(/\W+/g, "-").toLowerCase()}`;
  return (
    <div className="flex flex-col gap-gutter-xs">
      <label htmlFor={id} className="font-label text-label-md">{label}</label>
      <input
        id={id}
        type="file"
        accept={acceptOf(kind)}
        disabled={state.busy}
        className="text-body-sm file:mr-gutter-sm file:min-h-10 file:rounded file:border file:border-outline-variant file:bg-surface-card file:px-gutter-md file:font-label"
        onChange={(e) => {
          const input = e.target;
          const file = input.files?.[0];
          if (!file) return;
          setState({ busy: true });
          upload(kind, file)
            .then((document) => {
              onDone(document, file.name);
              setState({});
            })
            .catch((error: unknown) => setState({ error: error instanceof Error ? error.message : "The upload failed. Try again." }))
            .finally(() => (input.value = ""));
        }}
      />
      <p role={state.error ? "alert" : "status"} className={state.error ? "text-body-sm text-error" : "text-body-sm text-on-surface-muted"}>{state.error ?? (state.busy ? "Uploading and scanning the file..." : ruleOf(kind))}</p>
    </div>
  );
}
