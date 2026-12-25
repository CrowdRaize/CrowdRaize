import { useState } from "react";
import { Navigate, useNavigate } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { SelectField } from "@/features/startups/components/StartupFields";
import { ApiError } from "@/lib/api";
import { cn } from "@/lib/cn";
import { reloadMe } from "@/lib/session";
import { FileField, StepFrame, type FileState } from "../components/Bits";
import { SelfieCapture } from "../components/SelfieCapture";
import { DOC_LABEL, ID_TYPES } from "../constants";
import { fieldErrorsOf, onboardingMessage } from "../errors";
import { useSubmitVerification, useVerification, useWizardState } from "../hooks";
import { checkFile, POLICY, uploadDocument, waitForClean } from "../upload";
import type { DocKind, IdType } from "../types";

type K = "id_front" | "id_back" | "selfie";
const ALL: K[] = ["id_front", "id_back", "selfie"];
const blank: FileState = { file: null, busy: false, done: false, error: null };

/** Identity step. First time: choose the ID type and add three images. After a document request: only the requested ones. */
export function IdentityPage() {
  const navigate = useNavigate();
  const wiz = useWizardState();
  const ver = useVerification();
  const submit = useSubmitVerification();
  const [idType, setIdType] = useState<IdType | "">("");
  const [files, setFiles] = useState<Record<K, FileState>>({ id_front: blank, id_back: blank, selfie: blank });
  const [ids, setIds] = useState<Partial<Record<K, string>>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  if (wiz.isPending || ver.isPending) return <Loading label="Loading..." />;
  if (wiz.isError) return <LoadError error={wiz.error} onRetry={() => wiz.refetch()} what="Verification" />;
  const c = ver.data;
  // A case in progress or approved is shown on the status page; only a request for more documents or a rejection comes back here.
  if (c && !["document_requested", "rejected"].includes(c.status)) return <Navigate to="/onboarding/status" replace />;
  const resubmit = c?.status === "document_requested";
  const rejected = c?.status === "rejected";
  const needed: K[] = resubmit ? (c.requested_documents.filter((d): d is K => ALL.includes(d as K))) : ALL;
  const twoIdImages = needed.includes("id_front") && needed.includes("id_back");
  const notReady = wiz.data.next_step === "basics" || ["basics", "background", "startup_history", "preferences"].includes(wiz.data.next_step ?? "");
  const set = (k: K, s: Partial<FileState>) => setFiles((f) => ({ ...f, [k]: { ...f[k], ...s } }));

  async function pick(k: K, f: File) {
    setError(null);
    const bad = checkFile(k as DocKind, f);
    if (bad) return set(k, { file: f, done: false, busy: false, error: bad });
    set(k, { file: f, busy: true, done: false, error: null });
    try {
      const doc = await uploadDocument(k, f);
      await waitForClean(doc.id);
      setIds((m) => ({ ...m, [k]: doc.id }));
      set(k, { busy: false, done: true });
    } catch (e) {
      setIds((m) => ({ ...m, [k]: undefined }));
      set(k, { busy: false, done: false, error: onboardingMessage(e) });
    }
  }

  const ready = needed.every((k) => ids[k]) && (resubmit || idType !== "");
  async function onSubmit() {
    setError(null);
    setErrors({});
    try {
      await submit.mutateAsync({ ...(resubmit ? {} : { id_document_type: idType as IdType }), ...Object.fromEntries(needed.map((k) => [k, ids[k]])) });
      await reloadMe().catch(() => undefined);
      navigate("/onboarding/status", { replace: true });
    } catch (e) {
      setErrors(fieldErrorsOf(e));
      if (e instanceof ApiError && e.code === "verification_already_open") return navigate("/onboarding/status", { replace: true });
      setError(onboardingMessage(e));
    }
  }

  return (
    <StepFrame title="Verify your identity" intro={resubmit ? "We need a clearer or different copy of the documents below." : "Add a government photo ID and a selfie holding it. We check them to keep CrowdRaise safe. Files are scanned and stored encrypted."} error={error}>
      {notReady && <Alert tone="warning">Finish the earlier steps first; verification starts once your profile is complete.</Alert>}
      {rejected && <Alert title="Your last attempt was not approved">{c.reason || "Please submit new documents."}</Alert>}
      {resubmit && c.reason && <Alert tone="info" title="What we need">{c.reason}</Alert>}
      {!resubmit && <SelectField label="ID type" placeholder="Choose ID type" options={ID_TYPES} value={idType} onChange={(e) => setIdType(e.target.value as IdType)} error={errors.id_document_type} />}
      <div className={cn("grid gap-4", twoIdImages && "sm:grid-cols-2")}>
        {needed.map((k) =>
          k === "selfie" ? (
            <SelfieCapture
              key={k}
              label={DOC_LABEL[k]!}
              hint="Complete the quick head-movement check, then take a live selfie holding your ID."
              className={twoIdImages ? "sm:col-span-2" : undefined}
              state={{ ...files[k], error: files[k].error ?? errors[k] ?? null }}
              onCapture={(f) => pick(k, f)}
              onRetake={() => {
                setIds((m) => ({ ...m, selfie: undefined }));
                set(k, blank);
              }}
              disabled={notReady}
            />
          ) : (
            <FileField key={k} label={DOC_LABEL[k]!} hint={`${POLICY[k].label}. Make sure all four corners are visible and the text is readable.`} accept="image/jpeg,image/png" state={{ ...files[k], error: files[k].error ?? errors[k] ?? null }} onPick={(f) => pick(k, f)} disabled={notReady} />
          ),
        )}
      </div>
      <div className="flex justify-end border-t border-outline-variant pt-5">
        <Button type="button" className="sm:w-auto" disabled={!ready || notReady} loading={submit.isPending} loadingLabel="Submitting..." onClick={onSubmit}>
          Submit for verification
        </Button>
      </div>
    </StepFrame>
  );
}
