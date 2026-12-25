import { Link } from "react-router";
import { cn } from "@/lib/cn";
import { formatWhen } from "../format";
import type { Notification } from "../types";

/** One notification. Unread rows use the primary container tint (v2_06). Opening it marks it read and follows `path`. */
export function NotificationRow({ n, onOpen, compact }: { n: Notification; onOpen: (n: Notification) => void; compact?: boolean }) {
  const unread = n.read_at === null;
  const inApp = n.path.startsWith("/") && !n.path.startsWith("//");
  const body = (
    <>
      <span className="min-w-0 flex-1">
        <span className={cn("block font-title text-title-md", unread ? "text-on-primary-container" : "text-on-surface")}>
          {unread && <span className="mr-2 inline-block h-2 w-2 rounded-full bg-electric-blue align-middle" aria-hidden="true" />}
          {n.title}
          {unread && <span className="sr-only"> (unread)</span>}
        </span>
        {n.body && <span className={cn("block text-body-sm", unread ? "text-on-primary-container" : "text-on-surface-muted", compact && "line-clamp-2")}>{n.body}</span>}
      </span>
      <time dateTime={n.created_at} className={cn("shrink-0 text-body-sm tabular-nums", unread ? "text-on-primary-container" : "text-on-surface-muted")}>
        {formatWhen(n.created_at)}
      </time>
    </>
  );
  const cls = cn("flex w-full items-start justify-between gap-gutter-md text-left transition-colors duration-state-change", compact ? "p-gutter-md" : "p-gutter-lg", unread ? "bg-primary-container" : "bg-surface-card hover:bg-surface-muted");
  return inApp ? (
    <Link to={n.path} onClick={() => onOpen(n)} className={cls}>
      {body}
    </Link>
  ) : (
    <button type="button" onClick={() => onOpen(n)} className={cls}>
      {body}
    </button>
  );
}
