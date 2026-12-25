export type LinkKey = "linkedin" | "website" | "github";

/** Normalizes optional link inputs so bare domains (`linkedin.com/in/...`, `myportfolio.com`) and `http://` upgrade to `https://`. */
export function normalizeLinkInput(raw: string): string {
  const text = raw.trim();
  if (!text) return "";
  if (/^http:\/\//i.test(text)) return `https://${text.slice(7)}`;
  if (!text.includes("://") && text.includes(".") && !/\s/.test(text)) return `https://${text}`;
  return text;
}

export function buildLinksPayload(values: Record<LinkKey, string>): Partial<Record<LinkKey, string>> {
  const out: Partial<Record<LinkKey, string>> = {};
  for (const key of ["linkedin", "website", "github"] as const) {
    const normalized = normalizeLinkInput(values[key]);
    if (normalized) out[key] = normalized;
  }
  return out;
}

/** Routes a backend `errors.links` message to the specific input (`linkedin`, `website`, or `github`) it describes. */
export function linkFieldErrors(linksError?: string): Partial<Record<LinkKey, string>> {
  if (!linksError) return {};
  const lower = linksError.toLowerCase();
  if (lower.includes("website")) return { website: linksError };
  if (lower.includes("github")) return { github: linksError };
  if (lower.includes("linkedin")) return { linkedin: linksError };
  return { linkedin: linksError };
}
