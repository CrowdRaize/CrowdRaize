import { AlertCircle, CheckCircle2, Clock, FileQuestion, ShieldAlert, XCircle } from "lucide-react";
import { Alert } from "@/components/ui/Alert";
import { cn } from "@/lib/cn";
import type { CaseStatus } from "@/features/onboarding/types";
import { useAuthStore } from "@/stores/auth";

export function useHasKycPermission(): boolean {
  const admin = useAuthStore((s) => s.me?.admin);
  return !!admin && (admin.is_super_admin || admin.permissions.includes("kyc"));
}

export function KycPermissionDenied() {
  return (
    <div className="mx-auto max-w-2xl py-gutter-lg">
      <Alert title="KYC permission required">
        <span className="flex items-start gap-2">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>Your admin account does not include the <code className="font-mono">kyc</code> permission needed to review identity verifications.</span>
        </span>
      </Alert>
    </div>
  );
}

const STATUS_META: Record<CaseStatus, { label: string; tone: string; Icon: typeof Clock }> = {
  submitted: { label: "Submitted", tone: "bg-surface-muted text-on-surface-muted", Icon: Clock },
  auto_passed: { label: "Auto-passed", tone: "bg-[#19A89A]/15 text-[#006A61]", Icon: CheckCircle2 },
  needs_review: { label: "Needs review", tone: "bg-warning-container text-on-warning-container", Icon: AlertCircle },
  document_requested: { label: "Docs requested", tone: "bg-primary-container text-on-primary-container", Icon: FileQuestion },
  approved: { label: "Approved", tone: "bg-success-container text-on-success-container", Icon: CheckCircle2 },
  rejected: { label: "Rejected", tone: "bg-error-container text-on-error-container", Icon: XCircle },
};

export function CaseStatusBadge({ status }: { status: CaseStatus | string }) {
  const meta = STATUS_META[status as CaseStatus] ?? { label: status.replace(/_/g, " "), tone: "bg-surface-muted text-on-surface-muted", Icon: Clock };
  const Icon = meta.Icon;
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 font-label text-label-sm whitespace-nowrap", meta.tone)}>
      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      {meta.label}
    </span>
  );
}

export const ID_TYPE_LABEL: Record<string, string> = {
  drivers_licence: "Driver's licence",
  state_id: "State ID",
  passport: "Passport",
};
