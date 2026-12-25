import type { FieldValues, Path, UseFormSetError } from "react-hook-form";
import { ApiError } from "@/lib/api";

const wait = (s: number | null) => (s ? ` Try again in ${s >= 120 ? `${Math.ceil(s / 60)} minutes` : `${s} seconds`}.` : "");

/** A short, human sentence for a failed auth call. Uses the server's message when it is already user-facing. */
export function authMessage(e: unknown): string {
  if (!(e instanceof ApiError)) return "Something went wrong. Try again.";
  switch (e.code) {
    case "network_error":
      return e.message;
    case "invalid_credentials":
      return "Email or password is incorrect.";
    case "account_locked":
      return `${e.message}`;
    case "rate_limited":
      return `Too many requests.${wait(e.retryAfterS)}`;
    case "mfa_invalid_code": {
      const left = e.details.attempts_left;
      return `${e.message}${typeof left === "number" ? ` ${left} attempt${left === 1 ? "" : "s"} left.` : ""}`;
    }
    default:
      return e.status >= 500 ? "Something went wrong on our side. Try again." : e.message;
  }
}

/**
 * Puts `details.fields` from a 400 onto the matching form fields. Returns true if at least one field was matched, so the
 * caller can skip the generic banner. `map` renames backend keys (for example `new_password`) to form keys.
 */
export function applyFieldErrors<T extends FieldValues>(e: unknown, setError: UseFormSetError<T>, map: Record<string, Path<T>> = {}): boolean {
  if (!(e instanceof ApiError)) return false;
  let any = false;
  for (const [key, messages] of Object.entries(e.fieldErrors)) {
    const field = (map[key] ?? key) as Path<T>;
    if (messages?.length) {
      setError(field, { type: "server", message: messages[0] });
      any = true;
    }
  }
  return any;
}

/** Only same-app paths, so `?next=` cannot send someone to another site. */
export function safeNext(next: string | null): string | null {
  return next && next.startsWith("/") && !next.startsWith("//") ? next : null;
}
