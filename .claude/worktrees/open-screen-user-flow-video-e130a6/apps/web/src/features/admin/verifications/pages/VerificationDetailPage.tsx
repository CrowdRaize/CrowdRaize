import { AlertCircle, CheckCircle2, ExternalLink, FileText, HelpCircle, ImageOff, Maximize2, X, XCircle } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { ROLE_LABEL } from "@/app/nav";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { formatDate } from "@/features/platform/format";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { ApiError } from "@/lib/api";
import { cn } from "@/lib/cn";
import type { Role } from "@/stores/auth";
import { CaseStatusBadge, ID_TYPE_LABEL, KycPermissionDenied, useHasKycPermission } from "../components/StatusBadge";
import { useAdminVerificationDetail, useDecideVerification, useVerificationDocument } from "../hooks";
import type { VerificationDecision, VerificationDocKind } from "../types";

const DOC_KINDS: Array<{ kind: VerificationDocKind; label: string }> = [
  { kind: "id_front", label: "ID front" },
  { kind: "id_back", label: "ID back" },
  { kind: "selfie", label: "Live selfie holding ID" },
];

const CHECK_ICON = {
  pass: { Icon: CheckCircle2, tone: "text-[#006A61] bg-[#19A89A]/15", label: "Pass" },
  fail: { Icon: XCircle, tone: "text-error bg-error-container", label: "Fail" },
  uncertain: { Icon: HelpCircle, tone: "text-on-warning-container bg-warning-container", label: "Uncertain" },
} as const;

function DocumentCard({
  caseId,
  kind,
  label,
  available,
  imagesDeletedAt,
}: {
  caseId: string;
  kind: VerificationDocKind;
  label: string;
  available: boolean;
  imagesDeletedAt: string | null;
}) {
  const [zoomed, setZoomed] = useState(false);
  const q = useVerificationDocument(caseId, kind, available && !imagesDeletedAt);

  const gone =
    !!imagesDeletedAt ||
    (q.isError && q.error instanceof ApiError && q.error.status === 410) ||
    (q.isError && q.error instanceof ApiError && q.error.code === "images_deleted");
  const notFound = q.isError && q.error instanceof ApiError && q.error.status === 404;

  return (
    <div className="flex flex-col gap-gutter-sm rounded-md border border-outline-variant bg-surface p-gutter-md">
      <div className="flex items-center justify-between gap-gutter-xs">
        <h3 className="font-label text-label-md text-on-surface">{label}</h3>
        {q.data?.url && (
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setZoomed(true)}
              className="inline-flex items-center gap-1 font-label text-label-sm text-primary hover:underline"
              aria-label={`Zoom ${label}`}
            >
              <Maximize2 className="h-3.5 w-3.5" aria-hidden="true" /> Zoom
            </button>
            <a
              href={q.data.url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 font-label text-label-sm text-primary hover:underline"
            >
              <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" /> Open
            </a>
          </div>
        )}
      </div>

      {gone ? (
        <div className="flex aspect-[4/3] flex-col items-center justify-center rounded border border-outline-variant bg-surface-card p-4 text-center text-body-sm text-on-surface-muted">
          <ImageOff className="mb-2 h-6 w-6" aria-hidden="true" />
          Images deleted after account closure.
        </div>
      ) : !available || notFound ? (
        <div className="flex aspect-[4/3] flex-col items-center justify-center rounded border border-outline-variant bg-surface-card p-4 text-center text-body-sm text-on-surface-muted">
          <ImageOff className="mb-2 h-6 w-6" aria-hidden="true" />
          Document not available.
        </div>
      ) : q.isPending ? (
        <div className="flex aspect-[4/3] items-center justify-center rounded border border-outline-variant bg-surface-card">
          <Loading label={`Loading ${label}...`} />
        </div>
      ) : q.isError ? (
        <LoadError error={q.error} onRetry={() => void q.refetch()} what={label} />
      ) : (
        <button
          type="button"
          onClick={() => setZoomed(true)}
          className="group relative aspect-[4/3] w-full overflow-hidden rounded border border-outline-variant bg-surface-card"
        >
          <img src={q.data.url} alt={label} className="h-full w-full object-contain" />
        </button>
      )}

      {zoomed && q.data?.url && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`${label} zoomed preview`}
          className="fixed inset-0 z-50 flex items-center justify-center bg-deep-navy/80 p-4"
          onClick={() => setZoomed(false)}
        >
          <div className="relative max-h-[90vh] max-w-4xl overflow-auto rounded-md bg-surface-card p-4 shadow-card" onClick={(e) => e.stopPropagation()}>
            <div className="mb-3 flex items-center justify-between gap-4">
              <p className="font-title text-title-md">{label}</p>
              <button
                type="button"
                onClick={() => setZoomed(false)}
                className="inline-flex h-8 w-8 items-center justify-center rounded border border-outline-variant hover:bg-surface-muted"
                aria-label="Close zoom"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
            <img src={q.data.url} alt={label} className="max-h-[75vh] w-auto object-contain" />
          </div>
        </div>
      )}
    </div>
  );
}

const DEFAULT_APPROVE_REASON = "Identity documents and live selfie verified.";

export function VerificationDetailPage() {
  const { caseId = "" } = useParams();
  const allowed = useHasKycPermission();
  const detailQ = useAdminVerificationDetail(caseId, allowed);
  const decide = useDecideVerification(caseId);

  const [mode, setMode] = useState<VerificationDecision>("approve");
  const [reason, setReason] = useState(DEFAULT_APPROVE_REASON);
  const [kinds, setKinds] = useState<VerificationDocKind[]>(["selfie"]);
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  if (!allowed) return <KycPermissionDenied />;
  if (detailQ.isPending) return <Loading label="Loading verification case..." />;
  if (detailQ.isError) return <LoadError error={detailQ.error} onRetry={() => void detailQ.refetch()} what="Verification case" />;

  const c = detailQ.data;
  const canDecide = c.status === "auto_passed" || c.status === "needs_review";
  const checkEntries = Object.entries(c.checks ?? {});
  const profileEntries = Object.entries(c.applicant.profile ?? {}).filter(([, v]) => v !== null && v !== "" && (!Array.isArray(v) || v.length > 0));

  function switchMode(next: VerificationDecision) {
    setMode(next);
    setFormError(null);
    setFieldErrors({});
    setSuccessMsg(null);
    if (next === "approve" && !reason.trim()) setReason(DEFAULT_APPROVE_REASON);
    if (next !== "approve" && reason === DEFAULT_APPROVE_REASON) setReason("");
  }

  function toggleKind(kind: VerificationDocKind) {
    setKinds((prev) => (prev.includes(kind) ? prev.filter((k) => k !== kind) : [...prev, kind]));
  }

  async function submitDecision(e: React.FormEvent) {
    e.preventDefault();
    setFormError(null);
    setFieldErrors({});
    setSuccessMsg(null);

    const trimmed = reason.trim();
    const localErrors: Record<string, string> = {};
    if (trimmed.length < 10 || trimmed.length > 500) {
      localErrors.reason = "Use 10 to 500 characters.";
    }
    if (mode === "request_document" && kinds.length === 0) {
      localErrors.kinds = "Select at least one document to request.";
    }
    if (Object.keys(localErrors).length > 0) {
      setFieldErrors(localErrors);
      return;
    }

    try {
      const updated = await decide.mutateAsync({
        decision: mode,
        reason: trimmed,
        ...(mode === "request_document" ? { kinds } : {}),
      });
      setSuccessMsg(`Case updated to "${updated.status.replace(/_/g, " ")}".`);
    } catch (err) {
      if (err instanceof ApiError) {
        const mapped: Record<string, string> = {};
        for (const [k, v] of Object.entries(err.fieldErrors)) {
          if (v?.length) mapped[k] = v[0]!;
        }
        setFieldErrors(mapped);
        if (err.code === "invalid_case_state") {
          setFormError("This case is no longer in a reviewable state.");
        } else if (err.code === "conflict_of_interest") {
          setFormError("Conflict of interest: you cannot decide this verification case.");
        } else if (err.code === "validation_error") {
          setFormError(Object.keys(mapped).length ? "Check the highlighted fields." : err.message);
        } else {
          setFormError(err.message);
        }
      } else {
        setFormError("Could not submit decision. Try again.");
      }
    }
  }

  return (
    <div className="flex flex-col gap-gutter-lg">
      <header className="flex flex-wrap items-center justify-between gap-gutter-sm">
        <div className="flex flex-wrap items-center gap-gutter-sm">
          <Link to="/admin/verifications" className="font-label text-label-md text-primary hover:underline">
            ← Verification queue
          </Link>
          <span className="text-on-surface-muted">/</span>
          <h1 className="font-headline text-headline-sm text-on-surface">{c.applicant.full_name}</h1>
          <CaseStatusBadge status={c.status} />
        </div>
        <div className="tabular-nums text-body-sm text-on-surface-muted">
          Case <span className="font-mono">{c.id.slice(0, 8)}</span> · Attempt #{c.attempt} · {ID_TYPE_LABEL[c.id_document_type] ?? c.id_document_type}
        </div>
      </header>

      {/* Documents */}
      <section aria-label="Submitted verification documents" className="rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
        <h2 className="font-headline text-headline-sm text-on-surface">Submitted documents</h2>
        <p className="mb-gutter-md text-body-sm text-on-surface-muted">Compare the government ID against the live selfie holding the ID.</p>
        <div className="grid grid-cols-1 gap-gutter-md md:grid-cols-3">
          {DOC_KINDS.map(({ kind, label }) => (
            <DocumentCard
              key={kind}
              caseId={c.id}
              kind={kind}
              label={label}
              available={c.documents[kind]?.available ?? false}
              imagesDeletedAt={c.images_deleted_at}
            />
          ))}
        </div>
      </section>

      <div className="grid grid-cols-1 gap-gutter-lg xl:grid-cols-12">
        {/* Applicant & Auto-checks */}
        <div className="flex flex-col gap-gutter-lg xl:col-span-7">
          <section className="rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
            <h2 className="font-headline text-headline-sm text-on-surface">Applicant details</h2>
            <dl className="mt-gutter-md grid grid-cols-1 gap-gutter-sm text-body-sm tabular-nums sm:grid-cols-2">
              <div>
                <dt className="text-on-surface-muted">Role</dt>
                <dd className="font-medium text-on-surface">{ROLE_LABEL[c.applicant.role as Role] ?? c.applicant.role}</dd>
              </div>
              <div>
                <dt className="text-on-surface-muted">Account status</dt>
                <dd className="font-medium text-on-surface">{c.applicant.status.replace(/_/g, " ")}</dd>
              </div>
              <div>
                <dt className="text-on-surface-muted">Location</dt>
                <dd className="font-medium text-on-surface">{[c.applicant.country, c.applicant.state].filter(Boolean).join(" · ") || "—"}</dd>
              </div>
              <div>
                <dt className="text-on-surface-muted">Date of birth</dt>
                <dd className="font-medium text-on-surface">{c.applicant.date_of_birth ? formatDate(c.applicant.date_of_birth) : "—"}</dd>
              </div>
            </dl>

            {c.cv && (
              <div className="mt-gutter-md rounded border border-outline-variant bg-surface p-gutter-sm text-body-sm">
                <p className="flex items-center gap-1.5 font-label text-label-md text-on-surface">
                  <FileText className="h-4 w-4 text-[#006A61]" aria-hidden="true" /> CV extraction ({c.cv.latest_extraction_status})
                </p>
                <p className="mt-1 text-on-surface-muted">
                  Applied fields: {c.cv.applied_fields.length ? c.cv.applied_fields.join(", ") : "None"}
                </p>
              </div>
            )}

            {profileEntries.length > 0 && (
              <details className="mt-gutter-md">
                <summary className="cursor-pointer font-label text-label-md text-primary hover:underline">View submitted profile fields</summary>
                <dl className="mt-2 grid grid-cols-1 gap-2 rounded border border-outline-variant bg-surface p-gutter-sm text-body-sm">
                  {profileEntries.map(([k, v]) => (
                    <div key={k}>
                      <dt className="font-label text-label-sm uppercase text-on-surface-muted">{k.replace(/_/g, " ")}</dt>
                      <dd className="text-on-surface">{Array.isArray(v) ? v.map((x) => (typeof x === "object" ? JSON.stringify(x) : String(x))).join(", ") : typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
                    </div>
                  ))}
                </dl>
              </details>
            )}
          </section>

          <section className="rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
            <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
              <h2 className="font-headline text-headline-sm text-on-surface">Automated checks</h2>
              <span className="tabular-nums text-body-sm text-on-surface-muted">
                Mode: {c.check_mode} · Confidence: {c.confidence !== null ? `${Math.round(Number(c.confidence) * 100)}%` : "—"} (threshold {Math.round(Number(c.threshold) * 100)}%)
              </span>
            </div>
            {checkEntries.length === 0 ? (
              <p className="mt-gutter-sm text-body-sm text-on-surface-muted">No automated check details recorded.</p>
            ) : (
              <ul className="mt-gutter-md divide-y divide-outline-variant">
                {checkEntries.map(([name, outcome]) => {
                  const meta = CHECK_ICON[outcome.result] ?? CHECK_ICON.uncertain;
                  const Icon = meta.Icon;
                  return (
                    <li key={name} className="flex items-start justify-between gap-gutter-sm py-2.5 first:pt-0 last:pb-0">
                      <div>
                        <p className="font-label text-label-md text-on-surface">{name.replace(/_/g, " ")}</p>
                        {outcome.detail && <p className="text-body-sm text-on-surface-muted">{outcome.detail}</p>}
                      </div>
                      <span className={cn("inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 font-label text-label-sm", meta.tone)}>
                        <Icon className="h-3.5 w-3.5" aria-hidden="true" /> {meta.label}
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          {c.history.length > 0 && (
            <section className="rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
              <h2 className="font-headline text-headline-sm text-on-surface">Prior attempts</h2>
              <ul className="mt-gutter-md divide-y divide-outline-variant tabular-nums">
                {c.history.map((h) => (
                  <li key={h.id} className="flex flex-wrap items-center justify-between gap-gutter-sm py-2.5 first:pt-0 last:pb-0 text-body-sm">
                    <div>
                      <p className="font-medium text-on-surface">Attempt #{h.attempt}</p>
                      {h.reason && <p className="text-on-surface-muted">{h.reason}</p>}
                    </div>
                    <div className="flex items-center gap-2">
                      <CaseStatusBadge status={h.status} />
                      {h.decided_at && <span className="text-on-surface-muted">{formatDate(h.decided_at)}</span>}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>

        {/* Decision panel */}
        <section className="rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card xl:col-span-5 h-fit">
          <h2 className="font-headline text-headline-sm text-on-surface">Verification decision</h2>

          {successMsg && (
            <div className="mt-gutter-md">
              <Alert tone="success" title="Decision recorded">
                {successMsg}
              </Alert>
            </div>
          )}

          {!canDecide ? (
            <div className="mt-gutter-md flex flex-col gap-gutter-sm rounded border border-outline-variant bg-surface p-gutter-md text-body-sm">
              <p className="flex items-center gap-1.5 font-label text-label-md text-on-surface">
                <AlertCircle className="h-4 w-4 text-primary" aria-hidden="true" /> Case already decided
              </p>
              <p className="text-on-surface-muted">Status: {c.status.replace(/_/g, " ")}{c.decided_at ? ` · ${formatDate(c.decided_at)}` : ""}</p>
              {c.reason && <p className="text-on-surface">Reason: {c.reason}</p>}
              {c.requested_documents.length > 0 && <p className="text-on-surface-muted">Requested: {c.requested_documents.join(", ")}</p>}
            </div>
          ) : (
            <form onSubmit={(e) => void submitDecision(e)} className="mt-gutter-md flex flex-col gap-gutter-md">
              {formError && <Alert>{formError}</Alert>}

              <fieldset className="flex flex-col gap-gutter-xs">
                <legend className="mb-1 font-label text-label-md text-on-surface">Action</legend>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  {(
                    [
                      ["approve", "Approve"],
                      ["reject", "Reject"],
                      ["request_document", "Request docs"],
                    ] as const
                  ).map(([val, lbl]) => (
                    <button
                      key={val}
                      type="button"
                      aria-pressed={mode === val}
                      onClick={() => switchMode(val)}
                      className={cn(
                        "min-h-10 rounded border px-3 font-label text-label-md transition-colors motion-reduce:transition-none",
                        mode === val ? "border-primary bg-primary text-on-primary" : "border-outline-variant bg-surface hover:bg-surface-muted",
                      )}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>
              </fieldset>

              {mode === "request_document" && (
                <fieldset className="flex flex-col gap-gutter-xs">
                  <legend className="mb-1 font-label text-label-md text-on-surface">Documents to request</legend>
                  <div className="flex flex-col gap-2 rounded border border-outline-variant bg-surface p-gutter-sm">
                    {DOC_KINDS.map(({ kind, label }) => (
                      <label key={kind} className="flex items-center gap-2 text-body-sm">
                        <input
                          type="checkbox"
                          className="h-4 w-4"
                          checked={kinds.includes(kind)}
                          onChange={() => toggleKind(kind)}
                        />
                        <span>{label}</span>
                      </label>
                    ))}
                  </div>
                  {fieldErrors.kinds && <p role="alert" className="text-body-sm text-error">{fieldErrors.kinds}</p>}
                </fieldset>
              )}

              <div className="flex flex-col gap-gutter-xs">
                <label htmlFor="decision-reason" className="font-label text-label-md text-on-surface">
                  Reason (10–500 characters)
                </label>
                <textarea
                  id="decision-reason"
                  rows={4}
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder={mode === "approve" ? DEFAULT_APPROVE_REASON : "Explain clearly what is wrong or missing (10–500 characters)."}
                  className="w-full rounded border border-outline-variant bg-surface-card p-gutter-sm text-body-md text-on-surface focus:border-electric-blue focus:outline-none"
                />
                <div className="flex justify-between text-body-sm text-on-surface-muted tabular-nums">
                  <span>{fieldErrors.reason ? <span role="alert" className="text-error">{fieldErrors.reason}</span> : "Applicants may see this reason."}</span>
                  <span>{reason.trim().length}/500</span>
                </div>
              </div>

              <Button type="submit" loading={decide.isPending} loadingLabel="Submitting...">
                {mode === "approve" ? "Approve verification" : mode === "reject" ? "Reject verification" : "Send document request"}
              </Button>
            </form>
          )}
        </section>
      </div>
    </div>
  );
}
