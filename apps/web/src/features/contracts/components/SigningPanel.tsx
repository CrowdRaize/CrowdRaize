import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Clock, Edit3, FileText, History, Plus, RefreshCw, ShieldAlert, ShieldCheck, Trash2 } from "lucide-react";
import { useRef, useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { AiGeneratedLabel } from "@/features/platform/components/AiGeneratedLabel";
import { useLoadedConfig } from "@/features/platform/config-context";
import { termLabel } from "@/features/deals/terms";
import { formatWhen } from "@/features/platform/format";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { contractMessage } from "../errors";
import { k, useDraft } from "../hooks";
import type { ContractClause, ContractDetail, ContractDraftVersion, DraftResponse, Signature } from "../types";

type Party = "founder" | "investor";
type Action = "draft" | "draft/regenerate" | "draft/review" | "draft/approve" | "draft/request-changes" | "send" | "signing-url";

const CATEGORY_OPTIONS = [
  ["parties", "Parties"],
  ["investment", "Investment"],
  ["equity", "Equity"],
  ["milestones", "Milestones"],
  ["governance", "Governance"],
  ["negotiated", "Negotiated"],
  ["cooling_off", "Cooling-off"],
  ["legal", "Legal"],
  ["custom", "Custom"],
] as const;

function DraftStatusBanner({ current, contractStatus }: { current: ContractDraftVersion; contractStatus: string }) {
  const isFinalExecuted = ["AWAITING_FUNDING", "PARTIALLY_FUNDED", "COOLING_OFF", "ACTIVE", "COMPLETED"].includes(contractStatus);
  if (isFinalExecuted || current.legal_review_status === "legally_reviewed_final") {
    return (
      <div className="flex flex-wrap items-start gap-gutter-sm rounded-md border border-success/40 bg-success-container/40 p-gutter-md">
        <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-success" aria-hidden="true" />
        <div className="flex flex-1 flex-col gap-1">
          <p className="font-title text-title-sm text-on-surface">
            {isFinalExecuted ? "Finalized & Executed Agreement" : "Legally Reviewed & Mutually Approved Agreement"}
          </p>
          <p className="text-body-sm text-on-surface-muted">
            Version {current.version} has been approved by both parties{current.is_legally_reviewed ? " using a counsel-reviewed template" : ""}.
          </p>
        </div>
      </div>
    );
  }
  if (current.is_mutually_approved) {
    return (
      <div className="flex flex-wrap items-start gap-gutter-sm rounded-md border border-secondary/40 bg-secondary-container/40 p-gutter-md">
        <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-secondary" aria-hidden="true" />
        <div className="flex flex-1 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <p className="font-title text-title-sm text-on-surface">Mutually Approved Draft (v{current.version})</p>
            {current.ai_generated && <AiGeneratedLabel />}
          </div>
          <p className="text-body-sm text-on-surface-muted">
            Both Founder and Investor approved this draft. Note: this draft is informational and has not been independently reviewed by outside legal counsel unless separately reviewed before e-signature. Any further edit will create v{current.version + 1} and require renewed approval from both parties.
          </p>
        </div>
      </div>
    );
  }
  return (
    <div className="flex flex-wrap items-start gap-gutter-sm rounded-md border border-warning/40 bg-warning-container/40 p-gutter-md">
      <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-warning" aria-hidden="true" />
      <div className="flex flex-1 flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <p className="font-title text-title-sm text-on-surface">
            {current.ai_generated
              ? `AI-Generated Informational Draft (v${current.version}) — Not Finalized or Legally Reviewed`
              : `Edited Draft (v${current.version}) — Pending Mutual Approval`}
          </p>
          {current.ai_generated && <AiGeneratedLabel />}
        </div>
        <p className="text-body-sm text-on-surface-muted">
          Generated from the final mutually agreed deal terms{current.transcript_message_count > 0 ? ` and ${current.transcript_message_count} deal room message(s)` : ""}. Review, add, edit, or remove clauses below. Both Founder and Investor must approve the latest version before finalizing.
        </p>
      </div>
    </div>
  );
}

function ReviewStatus({ current, held, busy, onRestart }: { current: ContractDraftVersion; held: boolean; busy: boolean; onRestart: () => void }) {
  if (current.checks_complete === undefined) return null;
  if (!current.checks_complete)
    return (
      <div className="flex flex-wrap items-center gap-2 text-body-sm text-on-surface-muted" role="status">
        <span>The AI review of this version is still running. You can send the contract once it finishes.</span>
        <Button variant="ghost" className="w-auto" disabled={held || busy} loading={busy} onClick={onRestart}>
          Start the review again
        </Button>
      </div>
    );
  const last = current.review_report?.rounds.at(-1);
  if (!last) return null;
  return (
    <p className="text-body-sm text-on-surface-muted" role="status">
      {last.issue_count === 0
        ? "AI review: no problems found."
        : `AI review: ${last.issue_count} issue(s) found${last.high_count ? `, ${last.high_count} high-risk` : ""}.`}
    </p>
  );
}

function NumberCheck({ current }: { current: ContractDraftVersion }) {
  const check = current.numeric_check;
  if (!check) return null;
  if (!check.passed) {
    const names = [...new Set(check.mismatches.map((row) => termLabel(row.term_key.replace(".sum", ""))))];
    return <Alert tone="warning">{`The draft does not match the agreed terms: ${names.join(", ")}. Correct the clauses or regenerate the draft before approving.`}</Alert>;
  }
  return (
    <p className="text-body-sm text-on-surface-muted">
      Number check: all {check.checked_count} numbers match the agreed terms.
      {check.unmatched.length > 0 && ` Also in the clauses but not in your deal: ${[...new Set(check.unmatched.map((row) => row.value))].join(", ")}.`}
    </p>
  );
}

export function SigningPanel({ contract, party }: { contract: ContractDetail; party: Party }) {
  const { id, status, on_hold: held } = contract;
  const base = `/contracts/${id}`;
  const drafting = status === "DRAFT";
  const signing = status === "PENDING_SIGNATURES";
  const qc = useQueryClient();
  const { texts } = useLoadedConfig();

  const [showChanges, setShowChanges] = useState(false);
  const [changeReason, setChangeReason] = useState("");
  const [editing, setEditing] = useState(false);
  const [draftClauses, setDraftClauses] = useState<ContractClause[]>([]);
  const [editSummary, setEditSummary] = useState("");
  const [showVersions, setShowVersions] = useState(false);
  const [inspectVersion, setInspectVersion] = useState<ContractDraftVersion | null>(null);
  const pendingKey = useRef<{ action: Action; key: string } | null>(null);

  const draft = useDraft(id, drafting ? 8_000 : false);

  const versions = useQuery({
    queryKey: [...k.one(id), "versions"],
    queryFn: () => api<{ results: ContractDraftVersion[] }>(`${base}/versions`),
    enabled: showVersions || Boolean(draft.data?.status === "ready"),
  });

  const signatures = useQuery({
    queryKey: [...k.one(id), "signatures"],
    queryFn: () => api<{ results: Signature[] }>(`${base}/signatures`),
    enabled: signing,
    refetchInterval: 5_000,
  });

  const current = draft.data?.status === "ready" ? draft.data : null;
  const ownSignature = signatures.data?.results.find((row) => row.party === party);

  const invalidateAll = async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: k.one(id) }),
      qc.invalidateQueries({ queryKey: [...k.one(id), "draft"] }),
      qc.invalidateQueries({ queryKey: [...k.one(id), "versions"] }),
      qc.invalidateQueries({ queryKey: k.history(id) }),
      qc.invalidateQueries({ queryKey: k.list }),
      qc.invalidateQueries({ queryKey: ["deals"] }),
      qc.invalidateQueries({ queryKey: ["dashboards"] }),
    ]);
  };

  const action = useMutation({
    mutationFn: (operation: Action) => {
      const endpoint = operation === "draft/regenerate" ? "draft" : operation;
      const body =
        operation === "signing-url"
          ? { return_url: `${window.location.origin}/contracts/${id}/signing-complete` }
          : operation === "draft/regenerate"
            ? { regenerate: true }
            : current && (operation === "draft/approve" || operation === "draft/request-changes")
              ? {
                  version: current.version,
                  pdf_sha256: current.pdf_sha256,
                  ...(operation === "draft/request-changes" ? { reason: changeReason.trim() } : {}),
                }
              : undefined;
      if (operation === "signing-url") {
        return api<{ url: string }>(`${base}/${endpoint}`, { method: "POST", body });
      }
      if (pendingKey.current?.action !== operation) pendingKey.current = { action: operation, key: crypto.randomUUID() };
      return api<object>(`${base}/${endpoint}`, { method: "POST", body, idempotencyKey: pendingKey.current.key });
    },
    onSuccess: async (result, operation) => {
      pendingKey.current = null;
      if (operation === "draft/request-changes") {
        setShowChanges(false);
        setChangeReason("");
      }
      if ("url" in result && typeof result.url === "string") {
        window.location.assign(result.url);
      } else {
        await invalidateAll();
      }
    },
    onError: (error) => {
      if ((error as { status?: number }).status !== 0) pendingKey.current = null;
      void invalidateAll();
    },
  });

  const saveClauses = useMutation({
    mutationFn: () =>
      api<DraftResponse>(`${base}/draft/clauses`, {
        method: "PUT",
        body: { clauses: draftClauses, change_summary: editSummary.trim() },
      }),
    onSuccess: async () => {
      setEditing(false);
      setEditSummary("");
      await invalidateAll();
    },
  });

  const pdf = useQuery({
    queryKey: [...k.one(id), "approval-pdf", current?.pdf_sha256],
    queryFn: () => api<{ url: string }>(`${base}/pdf`),
    enabled: Boolean(current && current.scan_status === "clean"),
    refetchInterval: 60_000,
  });

  const signedPdf = useMutation({
    mutationFn: () => api<{ url: string }>(`${base}/signed-pdf`),
    onSuccess: ({ url }) => window.location.assign(url),
  });

  const error = action.error ?? saveClauses.error ?? draft.error ?? signatures.error ?? pdf.error ?? signedPdf.error;
  const approved = Boolean(current?.approvals.includes(party));
  const ready = current?.scan_status === "clean";
  const founderApproval = current?.approval_details?.find((a) => a.party === "founder");
  const investorApproval = current?.approval_details?.find((a) => a.party === "investor");
  const versionHistory = versions.data?.results ?? [];

  const startEditing = () => {
    if (!current) return;
    setDraftClauses(current.clauses.map((c) => ({ ...c })));
    setEditSummary("");
    setEditing(true);
  };

  return (
    <section id="draft-clauses" aria-labelledby="signing-heading" className="flex flex-col gap-gutter-md">
      <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
        <h2 id="signing-heading" className="font-title text-title-md">
          Contract Draft, Clauses &amp; Mutual Approval
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          {versionHistory.length > 0 && (
            <Button variant="ghost" className="w-auto" onClick={() => setShowVersions((v) => !v)}>
              <History className="h-4 w-4" aria-hidden="true" /> Version history ({versionHistory.length})
            </Button>
          )}
          {drafting && current && !editing && (
            <>
              <Button variant="secondary" className="w-auto" disabled={held || action.isPending} onClick={startEditing}>
                <Edit3 className="h-4 w-4" aria-hidden="true" /> Edit clauses
              </Button>
              <Button
                variant="ghost"
                className="w-auto"
                disabled={held || action.isPending}
                loading={action.isPending && action.variables === "draft/regenerate"}
                onClick={() => action.mutate("draft/regenerate")}
              >
                <RefreshCw className="h-4 w-4" aria-hidden="true" /> Regenerate draft
              </Button>
            </>
          )}
        </div>
      </div>

      <p className="text-body-sm text-on-surface-muted">{current?.disclaimer ?? texts.legal_disclaimer}</p>

      {error && <Alert tone="error">{contractMessage(error)}</Alert>}

      {draft.isPending && <p className="text-body-sm text-on-surface-muted">Loading contract draft…</p>}

      {drafting && draft.data?.status === "none" && (
        <div className="flex flex-col gap-gutter-sm rounded border border-outline-variant bg-surface p-gutter-md">
          <p className="text-body-md text-on-surface-muted">
            No contract draft has been generated yet. Generate a structured draft automatically from your final agreed deal terms and conversation transcript.
          </p>
          <Button
            className="self-start"
            disabled={held}
            loading={action.isPending}
            loadingLabel="Generating contract draft..."
            onClick={() => action.mutate("draft")}
          >
            Generate contract draft
          </Button>
        </div>
      )}

      {current && (
        <>
          <DraftStatusBanner current={current} contractStatus={status} />

          {editing ? (
            <form
              className="flex flex-col gap-gutter-md rounded-md border border-primary/40 bg-surface p-gutter-md"
              onSubmit={(e) => {
                e.preventDefault();
                saveClauses.mutate();
              }}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="font-title text-title-sm">
                  Editing Clauses (creates Draft v{current.version + 1})
                </h3>
                <Button
                  type="button"
                  variant="secondary"
                  className="w-auto"
                  onClick={() =>
                    setDraftClauses((prev) => [
                      ...prev,
                      {
                        id: `custom-${Date.now()}`,
                        title: `${prev.length + 1}. Additional Clause`,
                        category: "custom",
                        body: "",
                      },
                    ])
                  }
                >
                  <Plus className="h-4 w-4" aria-hidden="true" /> Add clause
                </Button>
              </div>

              {current.approvals.length > 0 && (
                <Alert tone="warning" title="Approvals will be reset">
                  This version currently has {current.approvals.length} approval(s). Saving edits will create v{current.version + 1} and require renewed mutual approval from both Founder and Investor.
                </Alert>
              )}

              <div className="flex flex-col gap-gutter-sm">
                {draftClauses.map((clause, idx) => (
                  <div key={clause.id || idx} className="flex flex-col gap-2 rounded border border-outline-variant bg-surface-card p-gutter-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <input
                        type="text"
                        aria-label={`Clause ${idx + 1} title`}
                        value={clause.title}
                        onChange={(e) =>
                          setDraftClauses((prev) => prev.map((c, i) => (i === idx ? { ...c, title: e.target.value } : c)))
                        }
                        minLength={2}
                        maxLength={160}
                        required
                        placeholder="Clause title"
                        className="min-h-9 flex-1 rounded border border-outline-variant bg-surface px-2.5 font-title text-title-sm"
                      />
                      <select
                        aria-label={`Clause ${idx + 1} category`}
                        value={clause.category}
                        onChange={(e) =>
                          setDraftClauses((prev) => prev.map((c, i) => (i === idx ? { ...c, category: e.target.value } : c)))
                        }
                        className="min-h-9 rounded border border-outline-variant bg-surface px-2 text-body-sm"
                      >
                        {CATEGORY_OPTIONS.map(([val, lbl]) => (
                          <option key={val} value={val}>
                            {lbl}
                          </option>
                        ))}
                      </select>
                      <Button
                        type="button"
                        variant="ghost"
                        className="w-auto text-error hover:bg-error-container"
                        disabled={draftClauses.length <= 1}
                        aria-label={`Remove clause ${idx + 1}`}
                        onClick={() => setDraftClauses((prev) => prev.filter((_, i) => i !== idx))}
                      >
                        <Trash2 className="h-4 w-4" aria-hidden="true" /> Remove
                      </Button>
                    </div>
                    <textarea
                      aria-label={`Clause ${idx + 1} body`}
                      rows={3}
                      value={clause.body}
                      onChange={(e) =>
                        setDraftClauses((prev) => prev.map((c, i) => (i === idx ? { ...c, body: e.target.value } : c)))
                      }
                      minLength={5}
                      maxLength={5000}
                      required
                      placeholder="Enter contractual clause wording..."
                      className="rounded border border-outline-variant bg-surface p-2.5 text-body-sm"
                    />
                  </div>
                ))}
              </div>

              <label className="flex flex-col gap-1">
                <span className="font-label text-label-md">Change summary (shown in version history)</span>
                <input
                  type="text"
                  maxLength={500}
                  value={editSummary}
                  onChange={(e) => setEditSummary(e.target.value)}
                  placeholder="e.g., Added quarterly reporting schedule and clarified IP assignment"
                  className="min-h-10 rounded border border-outline-variant bg-surface-card px-3 text-body-sm"
                />
              </label>

              <div className="flex flex-wrap gap-gutter-sm">
                <Button type="submit" className="w-auto" loading={saveClauses.isPending} loadingLabel="Saving version...">
                  Save Draft v{current.version + 1}
                </Button>
                <Button type="button" variant="secondary" className="w-auto" onClick={() => setEditing(false)}>
                  Cancel
                </Button>
              </div>
            </form>
          ) : (
            <div className="flex flex-col gap-gutter-sm">
              {current.clauses.length > 0 ? (
                current.clauses.map((clause) => (
                  <article key={clause.id} id={`clause-${clause.id}`} className="scroll-mt-gutter-lg rounded border border-outline-variant bg-surface p-gutter-md">
                    <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                      <h3 className="font-title text-title-sm text-on-surface">{clause.title}</h3>
                      <span className="rounded bg-surface-muted px-2 py-0.5 font-label text-label-sm capitalize text-on-surface-muted">
                        {clause.category.replace("_", " ")}
                      </span>
                    </div>
                    <p className="whitespace-pre-wrap text-body-sm text-on-surface">{clause.body}</p>
                  </article>
                ))
              ) : (
                <pre className="whitespace-pre-wrap rounded border border-outline-variant bg-surface p-gutter-md text-body-sm">
                  {current.content}
                </pre>
              )}
            </div>
          )}

          {showVersions && versionHistory.length > 0 && (
            <section aria-label="Contract version history" className="flex flex-col gap-gutter-sm rounded border border-outline-variant bg-surface p-gutter-md">
              <h3 className="font-title text-title-sm">Contract Version History</h3>
              <ul className="divide-y divide-outline-variant text-body-sm">
                {versionHistory.map((v) => (
                  <li key={v.version} className="flex flex-col gap-1 py-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-mono-md font-semibold">v{v.version}</span>
                        {v.superseded_at === null && (
                          <span className="rounded-full bg-primary-container px-2 py-0.5 font-label text-label-sm text-on-primary-container">
                            Current
                          </span>
                        )}
                        {v.ai_generated && <AiGeneratedLabel />}
                        <span className="text-on-surface-muted">
                          {v.approvals.length}/2 approved · {formatWhen(v.created_at)}
                          {v.created_by ? ` · by ${v.created_by.full_name}` : ""}
                        </span>
                      </div>
                      <button
                        type="button"
                        className="font-label text-label-sm text-primary hover:underline"
                        onClick={() => setInspectVersion(inspectVersion?.version === v.version ? null : v)}
                      >
                        {inspectVersion?.version === v.version ? "Hide clauses" : `Inspect (${v.clauses.length} clauses)`}
                      </button>
                    </div>
                    {v.change_summary && <p className="text-on-surface-muted">{v.change_summary}</p>}
                    {inspectVersion?.version === v.version && (
                      <div className="mt-2 flex flex-col gap-2 rounded border border-outline-variant bg-surface-card p-3">
                        {v.clauses.map((cl) => (
                          <div key={cl.id}>
                            <p className="font-label text-label-md">{cl.title}</p>
                            <p className="whitespace-pre-wrap text-body-sm text-on-surface-muted">{cl.body}</p>
                          </div>
                        ))}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {drafting && (
            <div className="flex flex-col gap-gutter-sm rounded border border-outline-variant bg-surface-muted/60 p-gutter-md">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="font-title text-title-sm tabular-nums">
                    Mutual Approval Status — Draft v{current.version} ({current.approvals.length} of 2 approved)
                  </p>
                  <div className="mt-1 flex flex-wrap gap-gutter-md font-label text-label-sm">
                    <span className={cn("inline-flex items-center gap-1", founderApproval ? "text-success" : "text-on-surface-muted")}>
                      {founderApproval ? <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" /> : <Clock className="h-3.5 w-3.5" aria-hidden="true" />}
                      Founder: {founderApproval ? `Approved (${formatWhen(founderApproval.approved_at)})` : "Pending"}
                    </span>
                    <span className={cn("inline-flex items-center gap-1", investorApproval ? "text-success" : "text-on-surface-muted")}>
                      {investorApproval ? <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" /> : <Clock className="h-3.5 w-3.5" aria-hidden="true" />}
                      Investor: {investorApproval ? `Approved (${formatWhen(investorApproval.approved_at)})` : "Pending"}
                    </span>
                  </div>
                </div>
                {pdf.data && (
                  <a
                    className="inline-flex items-center gap-1 font-label text-label-md text-primary underline"
                    href={pdf.data.url}
                    target="_blank"
                    rel="noreferrer"
                  >
                    <FileText className="h-4 w-4" aria-hidden="true" /> Review draft PDF
                  </a>
                )}
              </div>

              {!ready && (
                <p className="text-body-sm text-on-surface-muted">
                  {current.scan_status === "pending" ? "Scanning the PDF…" : "The PDF could not be cleared for approval."}
                </p>
              )}

              <NumberCheck current={current} />
              <ReviewStatus
                current={current}
                held={held}
                busy={action.isPending && action.variables === "draft/review"}
                onRestart={() => action.mutate("draft/review")}
              />

              <div className="flex flex-wrap gap-gutter-sm">
                <Button
                  className="w-auto"
                  disabled={held || !ready || approved || editing || action.isPending || current.numeric_check?.passed === false}
                  loading={action.isPending && action.variables === "draft/approve"}
                  onClick={() => action.mutate("draft/approve")}
                >
                  {approved ? `Approved v${current.version}` : `Approve Draft v${current.version}`}
                </Button>
                {current.approvals.length === 2 && (
                  <Button
                    variant="secondary"
                    className="w-auto"
                    disabled={held || editing || action.isPending || current.checks_complete === false}
                    loading={action.isPending && action.variables === "send"}
                    onClick={() => action.mutate("send")}
                  >
                    Send for e-signature
                  </Button>
                )}
                <Button
                  variant="ghost"
                  className="w-auto"
                  disabled={held || action.isPending}
                  onClick={() => setShowChanges((open) => !open)}
                >
                  Reopen deal negotiation
                </Button>
              </div>

              {showChanges && (
                <form
                  className="grid gap-gutter-sm pt-2"
                  onSubmit={(event) => {
                    event.preventDefault();
                    action.mutate("draft/request-changes");
                  }}
                >
                  <label htmlFor="contract-change-reason" className="font-label text-label-md">
                    Why do you want to cancel this contract and reopen deal negotiation?
                  </label>
                  <textarea
                    id="contract-change-reason"
                    className="rounded-md border border-outline-variant bg-surface-card p-2 text-body-sm"
                    value={changeReason}
                    onChange={(event) => setChangeReason(event.target.value)}
                    minLength={10}
                    maxLength={2000}
                    required
                  />
                  <Button variant="secondary" className="w-fit" type="submit" disabled={held || changeReason.trim().length < 10 || action.isPending}>
                    Reopen negotiation
                  </Button>
                </form>
              )}
            </div>
          )}
        </>
      )}

      {signing && (
        <>
          <ul className="grid gap-1 text-on-surface-muted">
            {signatures.data?.results.map((row) => (
              <li key={row.party} className="capitalize">
                {row.party} · {row.status}
              </li>
            ))}
          </ul>
          {ownSignature && ["sent", "viewed"].includes(ownSignature.status) && (
            <Button className="self-start" loading={action.isPending} onClick={() => action.mutate("signing-url")}>
              Open signing page
            </Button>
          )}
        </>
      )}

      {!drafting && !signing && status !== "TERMINATED" && (
        <Button className="self-start" variant="secondary" loading={signedPdf.isPending} onClick={() => signedPdf.mutate()}>
          Download signed PDF
        </Button>
      )}
    </section>
  );
}
