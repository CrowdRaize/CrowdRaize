import { BellOff, Loader2 } from "lucide-react";
import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import { HubHeader } from "../components/HubHeader";
import { NotificationRow } from "../components/NotificationRow";
import { useMarkAllRead, useMarkRead, useNotificationList, useUnreadCount } from "../hooks";
import type { Notification } from "../types";

export function NotificationsPage() {
  const [unreadOnly, setUnreadOnly] = useState(false);
  const list = useNotificationList(unreadOnly);
  const unread = useUnreadCount().data ?? 0;
  const markRead = useMarkRead();
  const markAll = useMarkAllRead();
  const items = list.data?.pages.flatMap((p) => p.results) ?? [];
  const open = (n: Notification) => !n.read_at && markRead.mutate(n.id);

  const tab = (on: boolean) => cn("rounded-full border px-3 py-1 font-label text-label-md", on ? "border-primary bg-primary-container text-on-primary-container" : "border-outline-variant bg-surface-card text-on-surface-muted hover:bg-surface-muted");

  return (
    <div className="mx-auto flex w-full max-w-[880px] flex-col gap-gutter-lg">
      <HubHeader />
      <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
        <div role="group" aria-label="Filter" className="flex gap-gutter-sm">
          <button type="button" aria-pressed={!unreadOnly} onClick={() => setUnreadOnly(false)} className={tab(!unreadOnly)}>
            All
          </button>
          <button type="button" aria-pressed={unreadOnly} onClick={() => setUnreadOnly(true)} className={tab(unreadOnly)}>
            Unread
          </button>
        </div>
        <Button variant="secondary" className="w-auto" disabled={unread === 0} loading={markAll.isPending} loadingLabel="Marking..." onClick={() => markAll.mutate()}>
          Mark all as read
        </Button>
      </div>

      {markAll.isError && <Alert>Could not mark notifications as read. Try again.</Alert>}

      {list.isPending ? (
        <p role="status" className="flex items-center gap-gutter-sm text-body-md text-on-surface-muted">
          <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" /> Loading notifications...
        </p>
      ) : list.isError ? (
        <Alert title="Notifications did not load">
          Check your connection and{" "}
          <button type="button" onClick={() => list.refetch()} className="font-label text-label-lg underline">
            try again
          </button>
          .
        </Alert>
      ) : items.length === 0 ? (
        <section className="flex flex-col items-center gap-gutter-sm rounded-md border border-outline-variant bg-surface-card p-section text-center shadow-card">
          <BellOff className="h-8 w-8 text-on-surface-muted" aria-hidden="true" />
          <h2 className="font-headline text-headline-sm">{unreadOnly ? "No unread notifications" : "No notifications yet"}</h2>
          <p className="max-w-[44ch] text-body-md text-on-surface-muted">
            {unreadOnly ? "You have read everything. Switch to All to see earlier notifications." : "Contract, payment and milestone updates will appear here as they happen."}
          </p>
        </section>
      ) : (
        <>
          <section aria-label="Notifications" className="divide-y divide-outline-variant overflow-hidden rounded-md border border-outline-variant bg-surface-card shadow-card">
            {items.map((n) => (
              <NotificationRow key={n.id} n={n} onOpen={open} />
            ))}
          </section>
          {list.hasNextPage && (
            <Button variant="secondary" className="mx-auto w-auto" loading={list.isFetchingNextPage} loadingLabel="Loading..." onClick={() => list.fetchNextPage()}>
              Load more
            </Button>
          )}
        </>
      )}
    </div>
  );
}
