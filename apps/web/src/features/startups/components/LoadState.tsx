import { Loader2 } from "lucide-react";
import { Link } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { ApiError } from "@/lib/api";
import { startupMessage } from "../errors";

export const Loading = ({ label = "Loading..." }: { label?: string }) => (
  <p role="status" className="flex items-center gap-gutter-sm text-body-md text-on-surface-muted">
    <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" /> {label}
  </p>
);

/** A failed query. 404 means "not yours or gone" (the API never answers 403 for other people's startups). */
export function LoadError({ error, onRetry, what = "This page" }: { error: unknown; onRetry?: () => void; what?: string }) {
  const notFound = error instanceof ApiError && error.status === 404;
  return (
    <Alert title={notFound ? "Not found" : `${what} did not load`}>
      {notFound ? (
        <>
          This startup does not exist or you do not have access.{" "}
          <Link to="/startups" className="font-label text-label-lg underline">
            Back to your startups
          </Link>
        </>
      ) : (
        <>
          {startupMessage(error)}{" "}
          {onRetry && (
            <button type="button" onClick={onRetry} className="font-label text-label-lg underline">
              Try again
            </button>
          )}
        </>
      )}
    </Alert>
  );
}
