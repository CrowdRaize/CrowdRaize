import { postToStorage, waitForClean } from "@/features/onboarding/upload";
import * as api from "./api";

/** Matches `kb_source` in files/policy.py. The type comes from the name: browsers often leave it empty for .md files. */
const MIMES: Record<string, string> = {
  pdf: "application/pdf",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  md: "text/markdown",
  txt: "text/plain",
};
const MAX_BYTES = 20 * 1048576;
export const ACCEPT = ".pdf,.docx,.md,.txt";

const mimeOf = (file: File) => MIMES[file.name.split(".").pop()?.toLowerCase() ?? ""];

export function checkFile(file: File): string | null {
  if (!mimeOf(file)) return "Use a PDF, Word (.docx), Markdown or text file.";
  if (file.size > MAX_BYTES) return "This file is larger than 20 MB.";
  if (file.size === 0) return "This file is empty.";
  return null;
}

/** Uploads the file and waits for the security scan. Resolves with the document id. */
export async function uploadSource(file: File): Promise<string> {
  const signed = await api.presign({ filename: file.name, size: file.size, mime: mimeOf(file)! });
  await postToStorage(signed, file);
  const uploaded = await api.completeUpload(signed.document_id);
  if (uploaded.scan_status !== "clean") await waitForClean(signed.document_id);
  return signed.document_id;
}
