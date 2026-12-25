import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { AiGeneratedLabel } from "@/features/platform/components/AiGeneratedLabel";
import { ApiError } from "@/lib/api";
import { useQueryClient } from "@tanstack/react-query";
import * as api from "../api";
import { onboardingMessage } from "../errors";
import { k } from "../hooks";
import type { CvExtraction } from "../types";
import { checkFile, POLICY, uploadDocument, waitForClean } from "../upload";
import { FileField, type FileState } from "./Bits";

const NAME: Record<string, string> = { headline: "Headline", background: "Background", skills: "Skills", education: "Education", links: "Links", startup_history: "Startup history", investor_type: "Investor type", industries: "Industries", stages: "Stages", risk_appetite: "Risk appetite", portfolio_history: "Portfolio", full_name: "Full name", country: "Country", state: "State" };
const show = (v: unknown): string => (v === null || v === undefined || v === "" ? "Empty" : Array.isArray(v) ? (v.length ? v.map(show).join(", ") : "Empty") : typeof v === "object" ? Object.entries(v as object).map(([a, b]) => `${a}: ${show(b)}`).join("; ") : String(v));
const preview = import.meta.env.DEV && import.meta.env.VITE_MOCK === "true";
const EXTRACTION_ERRORS: Record<string, string> = {
  cv_unreadable: "We couldn’t read enough text from this CV. Try a text-based PDF or an unprotected Word document.",
  ai_paused: "CV reading is temporarily unavailable. You can fill in your profile by hand.",
  ai_unavailable: "CV reading is temporarily unavailable. You can fill in your profile by hand.",
  ai_quota_exceeded: "The CV reading limit has been reached. You can fill in your profile by hand.",
};

/** Optional: upload a CV, let the AI read it, then accept suggestions one by one. Nothing is saved until you apply. */
export function CvImport({ onApplied }: { onApplied: (fields: string[]) => void }) {
  const qc = useQueryClient();
  const [file, setFile] = useState<FileState>({ file: null, busy: false, done: false, error: null });
  const [cv, setCv] = useState<CvExtraction | null>(null);
  const [picked, setPicked] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [applied, setApplied] = useState(false);

  async function pick(f: File) {
    setError(null);
    setCv(null);
    setApplied(false);
    const bad = checkFile("cv", f);
    if (bad) return setFile({ file: f, busy: false, done: false, error: bad });
    setFile({ file: f, busy: true, done: false, error: null });
    try {
      const doc = await uploadDocument("cv", f);
      await waitForClean(doc.id);
      const { cv_extraction_id } = await api.startCvMap(doc.id);
      setFile({ file: f, busy: false, done: true, error: null });
      setBusy(true);
      for (let i = 0; i < 45; i++) {
        const row = await api.getCv(cv_extraction_id);
        if (row.status === "failed") {
          throw new Error(EXTRACTION_ERRORS[row.error_code ?? ""] ?? "We couldn’t extract suggestions. Try again or fill in your profile by hand.");
        }
        if (row.status === "extracted") {
          setCv(row);
          setPicked(Object.fromEntries(Object.keys(row.diff).map((x) => [x, true])));
          return;
        }
        await new Promise((r) => setTimeout(r, 2000));
      }
      throw new Error("Reading your CV is taking longer than usual. Try again in a minute.");
    } catch (e) {
      setFile((s) => ({ ...s, busy: false, done: false, error: onboardingMessage(e) }));
    } finally {
      setBusy(false);
    }
  }

  async function apply() {
    if (!cv) return;
    setError(null);
    setBusy(true);
    try {
      const accepted = Object.fromEntries(Object.entries(cv.diff).filter(([name]) => picked[name]).map(([name, d]) => [name, d.suggested]));
      const profile = await api.applyCv(cv.id, accepted);
      qc.setQueryData(k.profile, profile);
      onApplied(Object.keys(accepted));
      setCv(null);
      setApplied(true);
    } catch (e) {
      const details = e instanceof ApiError ? Object.values(e.fieldErrors).flat().join(" ") : "";
      setError(details || onboardingMessage(e));
    } finally {
      setBusy(false);
    }
  }

  const names = cv ? Object.keys(cv.diff) : [];
  return (
    <div className="flex flex-col gap-3 rounded-md border border-outline-variant bg-surface p-4">
      <h2 className="font-title text-title-md">Fill this in from your CV (optional)</h2>
      {preview && <p className="text-body-sm text-on-surface-muted">This preview shows sample suggestions.</p>}
      <FileField label="CV" hint={POLICY.cv.label} accept=".pdf,.docx" state={file} onPick={pick} disabled={busy && !file.busy} />
      {busy && !file.busy && !cv && <p role="status" className="text-body-sm text-on-surface-muted">Reading your CV...</p>}
      {error && <Alert>{error}</Alert>}
      {applied && <Alert tone="success">The selected suggestions were added to your profile.</Alert>}
      {cv && (
        <div className="flex flex-col gap-gutter-sm">
          <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
            <p className="text-body-md">{names.length ? "Choose the suggestions to use. You can edit them afterwards." : "Nothing new to add from this CV."}</p>
            {!preview && <AiGeneratedLabel />}
          </div>
          {cv.truncated && <p className="text-body-sm text-on-surface-muted">Only the first part of a long CV was read.</p>}
          <ul className="flex flex-col gap-gutter-sm">
            {names.map((name) => (
              <li key={name} className="rounded border border-outline-variant bg-surface-card p-gutter-sm">
                <label className="flex items-start gap-gutter-sm">
                  <input type="checkbox" className="mt-1 h-4 w-4" checked={!!picked[name]} onChange={(e) => setPicked((p) => ({ ...p, [name]: e.target.checked }))} />
                  <span className="flex flex-col text-body-sm">
                    <span className="font-label text-label-lg">{NAME[name] ?? name}</span>
                    <span className="text-on-surface-muted">Now: {show(cv.diff[name]!.current)}</span>
                    <span>Suggested: {show(cv.diff[name]!.suggested)}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
          {names.length > 0 && (
            <Button type="button" className="w-auto self-start" loading={busy} loadingLabel="Applying..." disabled={!names.some((n) => picked[n])} onClick={apply}>
              Use selected
            </Button>
          )}
        </div>
      )}
    </div>
  );
}
