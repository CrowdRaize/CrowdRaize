import * as api from "./api";
import type { DocKind, DocumentInfo, Presign } from "./types";

/** Matches files/policy.py. The server re-checks the real content type, so this is only an early, friendly check. */
export const POLICY: Record<DocKind, { maxBytes: number; mimes: string[]; label: string }> = {
  cv: { maxBytes: 10 * 1048576, mimes: ["application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"], label: "PDF or Word (.docx), up to 10 MB" },
  id_front: { maxBytes: 8 * 1048576, mimes: ["image/jpeg", "image/png"], label: "JPG or PNG, up to 8 MB" },
  id_back: { maxBytes: 8 * 1048576, mimes: ["image/jpeg", "image/png"], label: "JPG or PNG, up to 8 MB" },
  selfie: { maxBytes: 8 * 1048576, mimes: ["image/jpeg", "image/png"], label: "JPG or PNG, up to 8 MB" },
};

export function checkFile(kind: DocKind, file: File): string | null {
  const p = POLICY[kind];
  if (!p.mimes.includes(file.type)) return `Use a file of this type: ${p.label}.`;
  if (file.size > p.maxBytes) return `This file is too large. ${p.label}.`;
  if (file.size === 0) return "This file is empty.";
  return null;
}

/** Presign, upload straight to storage, then confirm. */
export async function uploadDocument(kind: DocKind, file: File): Promise<DocumentInfo> {
  const signed = await api.presign({ kind, filename: file.name, size: file.size, mime: file.type });
  await postToStorage(signed, file);
  return api.completeUpload(signed.document_id);
}

/**
 * Storage is a different origin and takes the signed fields only: no cookies and no Authorization header, so this uses
 * plain `fetch`, not the API client.
 */
export async function postToStorage(signed: Pick<Presign, "upload_url" | "fields">, file: File): Promise<void> {
  const form = new FormData();
  for (const [k, v] of Object.entries(signed.fields)) form.append(k, v);
  form.append("file", file); // the file field must come last
  let res: Response;
  try {
    res = await fetch(signed.upload_url, { method: "POST", body: form });
  } catch {
    throw new Error("The upload could not reach storage. Check your connection and try again.");
  }
  if (!res.ok) throw new Error("The upload was rejected by storage. Try again.");
}

/** Resolves when the antivirus scan has finished (`clean`), rejects on `infected` / `error`, gives up after ~60 s. */
export async function waitForClean(id: string, intervalMs = 1500, tries = 40): Promise<DocumentInfo> {
  for (let i = 0; i < tries; i++) {
    const d = await api.getDocument(id);
    if (d.scan_status === "clean") return d;
    if (d.scan_status === "infected") throw new Error("This file was blocked by the security scan. Choose a different file.");
    if (d.scan_status === "error") throw new Error("The security scan failed for this file. Try uploading it again.");
    await new Promise((r) => setTimeout(r, intervalMs));
  }
  throw new Error("The security scan is taking longer than usual. Try again in a minute.");
}
