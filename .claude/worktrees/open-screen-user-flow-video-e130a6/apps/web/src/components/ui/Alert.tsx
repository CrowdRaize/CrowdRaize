import { AlertCircle, CheckCircle2, Info } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

const tones = {
  error: { box: "border-error/20 bg-error-container text-on-error-container", Icon: AlertCircle },
  success: { box: "border-success/20 bg-success-container text-on-success-container", Icon: CheckCircle2 },
  warning: { box: "border-warning/20 bg-warning-container text-on-warning-container", Icon: AlertCircle },
  info: { box: "border-primary/10 bg-primary-container text-on-primary-container", Icon: Info },
};

export function Alert({ tone = "error", title, children, className }: { tone?: keyof typeof tones; title?: string; children: ReactNode; className?: string }) {
  const { box, Icon } = tones[tone];
  return (
    <div role={tone === "error" ? "alert" : "status"} className={cn("flex items-start gap-gutter-sm rounded border p-gutter-md", box, className)}>
      <Icon className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
      <div className="flex-1 text-body-sm">
        {title && <p className="font-label text-label-lg">{title}</p>}
        <div>{children}</div>
      </div>
    </div>
  );
}
