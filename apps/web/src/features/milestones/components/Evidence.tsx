import { useMutation } from "@tanstack/react-query";
import { FileText } from "lucide-react";
import { Alert } from "@/components/ui/Alert";
import { formatDate } from "@/features/platform/format";
import { api } from "@/lib/api";
import { milestoneMessage } from "../errors";
import type { Milestone } from "../types";

const size = (bytes: number) => (bytes < 1048576 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1048576).toFixed(1)} MB`);

export function Evidence({ milestone: { evidence, submitted_at } }: { milestone: Milestone }) {
  // Links expire quickly, so each click asks for a new one.
  const open = useMutation({ mutationFn: (id: string) => api<{ url: string }>(`/files/${id}/download`), onSuccess: ({ url }) => void window.open(url, "_blank", "noopener") });
  if (!evidence) return null;
  return (
    <div className="flex flex-col gap-gutter-xs rounded border border-outline-variant bg-surface-card p-gutter-sm text-body-sm">
      <p className="font-label text-label-md">Evidence{submitted_at && ` sent on ${formatDate(submitted_at)}`}</p>
      <p className="whitespace-pre-wrap break-words">{evidence.text}</p>
      {evidence.documents.length > 0 && (
        <ul aria-label="Evidence files" className="flex flex-col gap-1">
          {evidence.documents.map((d) => (
            <li key={d.id}>
              <button type="button" disabled={open.isPending} onClick={() => open.mutate(d.id)} className="inline-flex items-center gap-1 text-left font-label text-label-md text-primary hover:underline">
                <FileText className="h-4 w-4 shrink-0" aria-hidden="true" /> {d.filename} ({size(d.size_bytes)})
              </button>
            </li>
          ))}
        </ul>
      )}
      {open.isError && <Alert>{milestoneMessage(open.error)}</Alert>}
    </div>
  );
}
