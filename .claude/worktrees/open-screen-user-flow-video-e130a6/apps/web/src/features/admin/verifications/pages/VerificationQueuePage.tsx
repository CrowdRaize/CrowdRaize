import { AlertTriangle, ArrowLeft, ArrowRight, CheckCircle2, Clock, HelpCircle, XCircle } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { ROLE_LABEL } from "@/app/nav";
import { Button } from "@/components/ui/Button";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { cn } from "@/lib/cn";
import type { Role } from "@/stores/auth";
import { CaseStatusBadge, ID_TYPE_LABEL, KycPermissionDenied, useHasKycPermission } from "../components/StatusBadge";
import { useAdminVerificationList } from "../hooks";

const FILTERS = [
  { key: "auto_passed,needs_review", label: "Open queue" },
  { key: "approved", label: "Approved" },
  { key: "rejected", label: "Rejected" },
  { key: "document_requested", label: "Document requested" },
] as const;

const NOTICE_AFTER_BUSINESS_DAYS = 3;

export function VerificationQueuePage() {
  const allowed = useHasKycPermission();
  const [statusFilter, setStatusFilter] = useState<string>(FILTERS[0].key);
  const [cursorStack, setCursorStack] = useState<Array<string | null>>([null]);
  const currentCursor = cursorStack[cursorStack.length - 1] ?? null;

  const q = useAdminVerificationList(statusFilter, currentCursor, allowed);

  if (!allowed) return <KycPermissionDenied />;

  function selectFilter(next: string) {
    setStatusFilter(next);
    setCursorStack([null]);
  }

  const rows = q.data?.results ?? [];
  const nextCursor = q.data?.next_cursor ?? null;

  return (
    <div className="flex flex-col gap-gutter-lg">
      <header className="flex flex-wrap items-center justify-between gap-gutter-sm">
        <div>
          <h1 className="font-headline text-headline-sm text-on-surface">Identity verification reviews</h1>
          <p className="text-body-sm text-on-surface-muted">Review applicant IDs and live selfies. Open queue shows oldest cases first.</p>
        </div>
        <Link to="/app" className="font-label text-label-md text-primary hover:underline">
          ← Operations center
        </Link>
      </header>

      <div role="tablist" aria-label="Verification status filter" className="flex flex-wrap gap-gutter-sm">
        {FILTERS.map((f) => {
          const active = statusFilter === f.key;
          return (
            <button
              key={f.key}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => selectFilter(f.key)}
              className={cn(
                "inline-flex min-h-9 items-center rounded-full border px-3.5 font-label text-label-md transition-colors motion-reduce:transition-none",
                active ? "border-primary bg-primary text-on-primary" : "border-outline-variant bg-surface-card text-on-surface hover:bg-surface-muted",
              )}
            >
              {f.label}
            </button>
          );
        })}
      </div>

      {q.isPending ? (
        <Loading label="Loading verification queue..." />
      ) : q.isError ? (
        <LoadError error={q.error} onRetry={() => void q.refetch()} what="Verification queue" />
      ) : rows.length === 0 ? (
        <div className="rounded-md border border-outline-variant bg-surface-card p-gutter-lg text-center shadow-card">
          <p className="font-title text-title-md text-on-surface">No verification cases in this view</p>
          <p className="mt-1 text-body-sm text-on-surface-muted">Switch status filters above to inspect other cases.</p>
        </div>
      ) : (
        <section className="overflow-hidden rounded-md border border-outline-variant bg-surface-card shadow-card">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[780px] border-collapse text-left text-body-sm tabular-nums">
              <thead>
                <tr className="border-b border-outline-variant bg-surface font-label text-label-sm uppercase text-on-surface-muted">
                  <th scope="col" className="px-gutter-md py-3">Applicant</th>
                  <th scope="col" className="px-gutter-md py-3">Status</th>
                  <th scope="col" className="px-gutter-md py-3">Attempt / ID</th>
                  <th scope="col" className="px-gutter-md py-3">Auto-checks</th>
                  <th scope="col" className="px-gutter-md py-3">Waiting</th>
                  <th scope="col" className="px-gutter-md py-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-outline-variant">
                {rows.map((item) => {
                  const overdue = (item.business_days_waiting ?? 0) >= NOTICE_AFTER_BUSINESS_DAYS && ["auto_passed", "needs_review"].includes(item.status);
                  const loc = [item.user.country, item.user.state].filter(Boolean).join(" · ") || "—";
                  const confPct = item.confidence !== null ? `${Math.round(Number(item.confidence) * 100)}%` : "—";
                  return (
                    <tr key={item.id} className="hover:bg-surface/60">
                      <td className="px-gutter-md py-3">
                        <p className="font-title text-title-md text-on-surface">{item.user.full_name}</p>
                        <p className="text-body-sm text-on-surface-muted">
                          {ROLE_LABEL[item.user.role as Role] ?? item.user.role} · {loc}
                        </p>
                      </td>
                      <td className="px-gutter-md py-3">
                        <CaseStatusBadge status={item.status} />
                      </td>
                      <td className="px-gutter-md py-3">
                        <p className="font-medium text-on-surface">Attempt #{item.attempt}</p>
                        <p className="text-on-surface-muted">{ID_TYPE_LABEL[item.id_document_type] ?? item.id_document_type}</p>
                      </td>
                      <td className="px-gutter-md py-3">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="inline-flex items-center gap-1 text-[#006A61]" title="Passed checks">
                            <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" /> {item.checks_summary.pass}
                          </span>
                          <span className="inline-flex items-center gap-1 text-error" title="Failed checks">
                            <XCircle className="h-3.5 w-3.5" aria-hidden="true" /> {item.checks_summary.fail}
                          </span>
                          <span className="inline-flex items-center gap-1 text-warning" title="Uncertain checks">
                            <HelpCircle className="h-3.5 w-3.5" aria-hidden="true" /> {item.checks_summary.uncertain}
                          </span>
                          <span className="text-on-surface-muted">· {confPct}</span>
                        </div>
                      </td>
                      <td className="px-gutter-md py-3">
                        {item.business_days_waiting !== null ? (
                          <span className={cn("inline-flex items-center gap-1", overdue ? "font-medium text-error" : "text-on-surface-muted")}>
                            {overdue ? <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" /> : <Clock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
                            {`${item.business_days_waiting} business day${item.business_days_waiting === 1 ? "" : "s"}${overdue ? " (overdue)" : ""}`}
                          </span>
                        ) : (
                          <span className="text-on-surface-muted">—</span>
                        )}
                      </td>
                      <td className="px-gutter-md py-3 text-right">
                        <Link
                          to={`/admin/verifications/${item.id}`}
                          className="inline-flex items-center gap-1 whitespace-nowrap rounded-md border border-primary px-3 py-1.5 font-label text-label-md text-primary transition-colors hover:bg-primary hover:text-on-primary motion-reduce:transition-none"
                        >
                          Review →
                        </Link>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="flex items-center justify-between border-t border-outline-variant bg-surface px-gutter-md py-3">
            <Button
              type="button"
              variant="secondary"
              className="w-auto"
              disabled={cursorStack.length <= 1}
              onClick={() => setCursorStack((s) => (s.length > 1 ? s.slice(0, -1) : s))}
            >
              <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Previous
            </Button>
            <span className="tabular-nums text-body-sm text-on-surface-muted">Page {cursorStack.length}</span>
            <Button
              type="button"
              variant="secondary"
              className="w-auto"
              disabled={!nextCursor}
              onClick={() => nextCursor && setCursorStack((s) => [...s, nextCursor])}
            >
              Next <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Button>
          </div>
        </section>
      )}
    </div>
  );
}
