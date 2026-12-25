import { cn } from "@/lib/cn";

/** Same scoring as the Stitch sign-up screen (0 to 4). Guidance only: the backend is the authority on weak passwords. */
export function scorePassword(value: string): number {
  let s = 0;
  if (value.length >= 8) s++;
  if (value.length >= 12) s++;
  if (/[A-Z]/.test(value) && /[0-9]/.test(value)) s++;
  if (/[^A-Za-z0-9]/.test(value)) s++;
  return s;
}

const bars = ["bg-error", "bg-warning", "bg-electric-blue", "bg-primary"];
const labels = ["Weak", "Fair", "Good", "Strong"];

export function PasswordStrength({ value }: { value: string }) {
  const score = scorePassword(value);
  return (
    <div className="flex flex-col gap-1" aria-live="polite">
      <div className="grid grid-cols-4 gap-1.5" aria-hidden="true">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className={cn("h-1.5 rounded-full transition-colors duration-state-change", i < score ? bars[score - 1] : "bg-surface-muted")} />
        ))}
      </div>
      <div className="flex items-center justify-between">
        <span className="text-body-sm text-on-surface-muted">Use 12 or more characters with an uppercase letter, a number and a symbol</span>
        <span className="font-label text-label-md text-on-surface-muted">{value ? labels[Math.max(0, score - 1)] : ""}</span>
      </div>
    </div>
  );
}
