import type { DocumentInfo, Presign } from "@/features/onboarding/types";
import { postToStorage, waitForClean } from "@/features/onboarding/upload";
import { api } from "@/lib/api";

/** Matches files/policy.py. Browsers report zip files differently, so the file name decides. */
const RULES = {
  agent_package: { mb: 50, mimes: { zip: "application/zip", json: "application/json" } as Record<string, string>, label: "ZIP or JSON, up to 50 MB" },
  other: { mb: 10, mimes: { png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg" } as Record<string, string>, label: "PNG or JPG, up to 10 MB" },
};
export type UploadKind = keyof typeof RULES;
export const acceptOf = (kind: UploadKind) => Object.keys(RULES[kind].mimes).map((ext) => `.${ext}`).join(",");
export const ruleOf = (kind: UploadKind) => RULES[kind].label;

/** Uploads one file and waits for the security scan. Resolves with its document id. */
export async function upload(kind: UploadKind, file: File): Promise<string> {
  const rule = RULES[kind];
  const mime = rule.mimes[file.name.split(".").pop()?.toLowerCase() ?? ""];
  if (!mime || file.size > rule.mb * 1048576 || file.size === 0) throw new Error(`Use a file of this type: ${rule.label}.`);
  const signed = await api<Presign>("/files/presign", { method: "POST", body: { kind, filename: file.name, size: file.size, mime } });
  await postToStorage(signed, file);
  const uploaded = await api<DocumentInfo>(`/files/${signed.document_id}/complete`, { method: "POST" });
  if (uploaded.scan_status !== "clean") await waitForClean(signed.document_id);
  return signed.document_id;
}
