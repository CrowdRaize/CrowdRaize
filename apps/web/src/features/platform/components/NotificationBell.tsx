import { Bell, Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { badgeCount } from "../format";
import { useMarkAllRead, useMarkRead, useRecentNotifications, useUnreadCount } from "../hooks";
import type { Notification } from "../types";
import { NotificationRow } from "./NotificationRow";

/** Bell with an unread badge (capped at 99+) and a popover of the 10 latest notifications. */
export function NotificationBell() {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const count = useUnreadCount();
  const recent = useRecentNotifications(open);
  const markRead = useMarkRead();
  const markAll = useMarkAllRead();
  const unread = count.data ?? 0;

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    const onDown = (e: MouseEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDown);
    };
  }, [open]);

  const openItem = (n: Notification) => {
    if (!n.read_at) markRead.mutate(n.id);
    setOpen(false);
  };

  return (
    <div ref={box} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={unread > 0 ? `Notifications, ${badgeCount(unread)} unread` : "Notifications"}
        className="relative flex h-10 w-10 items-center justify-center rounded text-on-surface-muted hover:bg-surface-muted hover:text-on-surface"
      >
        <Bell className="h-5 w-5" aria-hidden="true" />
        {unread > 0 && (
          <span className="absolute -right-0.5 -top-0.5 min-w-[18px] rounded-full bg-error px-1 text-center font-label text-label-sm tabular-nums text-on-error">{badgeCount(unread)}</span>
        )}
      </button>
      {open && (
        <div role="dialog" aria-label="Notifications" className="absolute right-0 z-40 mt-2 w-[min(380px,calc(100vw-32px))] overflow-hidden rounded-md border border-outline-variant bg-surface-card shadow-[0_12px_32px_rgba(11,40,80,0.12)]">
          <div className="flex items-center justify-between border-b border-outline-variant px-gutter-md py-gutter-sm">
            <h2 className="font-title text-title-md">Notifications</h2>
            <button type="button" disabled={unread === 0 || markAll.isPending} onClick={() => markAll.mutate()} className="font-label text-label-md text-primary hover:underline disabled:cursor-not-allowed disabled:text-on-surface-muted disabled:no-underline">
              Mark all as read
            </button>
          </div>
          <div className="max-h-[420px] divide-y divide-outline-variant overflow-y-auto">
            {recent.isPending && (
              <p role="status" className="flex items-center gap-gutter-sm p-gutter-lg text-body-sm text-on-surface-muted">
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> Loading notifications...
              </p>
            )}
            {recent.isError && (
              <div className="p-gutter-md">
                <Alert>
                  Could not load notifications.{" "}
                  <button type="button" onClick={() => recent.refetch()} className="font-label text-label-lg underline">
                    Try again
                  </button>
                </Alert>
              </div>
            )}
            {recent.data?.length === 0 && <p className="p-gutter-lg text-center text-body-sm text-on-surface-muted">You're all caught up. New notifications appear here.</p>}
            {recent.data?.map((n) => <NotificationRow key={n.id} n={n} onOpen={openItem} compact />)}
          </div>
          <Link to="/notifications" onClick={() => setOpen(false)} className="block border-t border-outline-variant px-gutter-md py-gutter-sm text-center font-label text-label-lg text-primary hover:bg-surface-muted">
            View all notifications
          </Link>
        </div>
      )}
    </div>
  );
}
