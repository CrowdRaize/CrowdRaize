import { CheckCircle2, CreditCard, Info, X, AlertCircle } from "lucide-react";

export interface ToastItem {
  id: string;
  level: "info" | "success" | "error" | "payment";
  message: string;
  detail?: string;
}

interface ToastStackProps {
  toasts: ToastItem[];
  onDismiss: (id: string) => void;
}

export function ToastStack({ toasts, onDismiss }: ToastStackProps) {
  if (toasts.length === 0) return null;

  return (
    <div
      className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 max-w-sm w-full pointer-events-none"
      aria-live="polite"
      role="status"
    >
      {toasts.map((toast) => {
        const styles =
          toast.level === "error"
            ? "bg-error-container border-error/30 text-on-error-container"
            : toast.level === "success" || toast.level === "payment"
              ? "bg-success-container border-teal/40 text-on-success-container"
              : "bg-primary-container border-royal-blue/25 text-on-primary-container";

        const Icon =
          toast.level === "error"
            ? AlertCircle
            : toast.level === "payment"
              ? CreditCard
              : toast.level === "success"
                ? CheckCircle2
                : Info;

        return (
          <div
            key={toast.id}
            className={`pointer-events-auto flex items-start gap-3 rounded-md border px-4 py-3 shadow-card ${styles}`}
          >
            <Icon className="h-4 w-4 mt-0.5 shrink-0" aria-hidden="true" />
            <div className="flex-1 min-w-0">
              <p className="text-sm font-semibold leading-snug">{toast.message}</p>
              {toast.detail ? (
                <p className="text-xs opacity-85 mt-0.5 tabular-nums">{toast.detail}</p>
              ) : null}
            </div>
            <button
              type="button"
              onClick={() => onDismiss(toast.id)}
              aria-label="Dismiss notification"
              className="p-0.5 rounded hover:bg-black/5 focus:outline-none focus:ring-2 focus:ring-electric-blue"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
