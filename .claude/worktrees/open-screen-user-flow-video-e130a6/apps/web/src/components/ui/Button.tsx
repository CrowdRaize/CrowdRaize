import { Loader2 } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";

type Props = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost";
  loading?: boolean;
  /** Label shown while `loading` (progressive tense, per the design system voice). */
  loadingLabel?: string;
  children: ReactNode;
};

const variants = {
  primary: "bg-primary text-on-primary hover:bg-primary-hover",
  secondary: "border border-outline-variant bg-surface-card text-on-surface hover:bg-surface-muted",
  ghost: "text-electric-blue hover:bg-primary-container",
};

export function Button({ variant = "primary", loading, loadingLabel, children, className, disabled, type = "button", ...rest }: Props) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={cn(
        "inline-flex min-h-[44px] w-full items-center justify-center gap-gutter-sm rounded px-gutter-lg py-gutter-sm font-label text-label-lg transition-colors duration-state-change ease-out focus-visible:ring-2 focus-visible:ring-electric-blue/30 disabled:cursor-not-allowed disabled:opacity-70",
        variants[variant],
        className,
      )}
      {...rest}
    >
      {loading && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
      <span>{loading && loadingLabel ? loadingLabel : children}</span>
    </button>
  );
}
