import { useQueryClient } from "@tanstack/react-query";
import { Bot, Check, CheckCheck, EyeOff, SendHorizontal } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import { formatWhen } from "@/features/platform/format";
import { Loading } from "@/features/startups/components/LoadState";
import { getMessages, markRead } from "../api";
import { dealMessage } from "../errors";
import { k, mergeMessage, useMessages, useSendMessage } from "../hooks";
import type { RoomLive } from "../realtime";
import type { DealDetail, History, Message } from "../types";

const MAX = 4000;

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0]!.slice(0, 2).toUpperCase();
  return `${parts[0]![0]}${parts[parts.length - 1]![0]}`.toUpperCase();
}

function Bubble({ m, deal, seenByThem }: { m: Message; deal: DealDetail; seenByThem: boolean }) {
  if (m.sender_kind === "system") {
    return (
      <li className="flex justify-center py-1">
        <span className="rounded-full bg-surface-muted px-3 py-1 font-label text-label-sm text-on-surface-muted">{m.body}</span>
      </li>
    );
  }
  if (m.hidden || m.body === null) {
    return (
      <li className="flex justify-center py-1">
        <span className="inline-flex items-center gap-1.5 rounded-full border border-dashed border-outline-variant bg-surface-card px-3 py-1 text-body-sm italic text-on-surface-muted">
          <EyeOff className="h-3.5 w-3.5" aria-hidden="true" /> This message was hidden by a moderator.
        </span>
      </li>
    );
  }
  if (m.sender_kind === "orchestrator") {
    return (
      <li className="flex justify-center py-1">
        <div className="max-w-[85%] rounded-2xl border border-tertiary/25 bg-tertiary-container px-4 py-2.5 text-body-sm text-on-tertiary-container">
          <p className="mb-1 flex items-center gap-1.5 font-label text-label-sm">
            <Bot className="h-3.5 w-3.5" aria-hidden="true" /> CrowdRaise assistant
          </p>
          <p className="whitespace-pre-wrap break-words">{m.body}</p>
        </div>
      </li>
    );
  }

  const mine = m.sender_kind === deal.my_party;
  return (
    <li className={cn("flex items-end gap-2", mine ? "justify-end" : "justify-start")}>
      {!mine && (
        <span
          aria-hidden="true"
          className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-secondary-container font-label text-label-sm text-on-secondary-container"
        >
          {initials(deal.counterpart.full_name)}
        </span>
      )}
      <div className={cn("flex max-w-[78%] flex-col gap-1", mine ? "items-end" : "items-start")}>
        <div
          className={cn(
            "rounded-2xl px-4 py-2.5 text-body-sm shadow-card",
            mine
              ? "rounded-br-sm bg-primary text-on-primary"
              : "rounded-bl-sm border border-outline-variant bg-surface-card text-on-surface",
          )}
        >
          <p className="whitespace-pre-wrap break-words leading-relaxed">{m.body}</p>
        </div>
        <div className="flex items-center gap-1.5 px-1 text-label-sm text-on-surface-muted">
          <span className="tabular-nums">{formatWhen(m.created_at)}</span>
          {mine && (
            <span className="inline-flex items-center gap-0.5" aria-label={seenByThem ? "Read" : "Sent"}>
              {seenByThem ? (
                <CheckCheck className="h-3.5 w-3.5 text-electric-blue" aria-hidden="true" />
              ) : (
                <Check className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              <span className="sr-only">{seenByThem ? "Read" : "Sent"}</span>
            </span>
          )}
        </div>
      </div>
    </li>
  );
}

/** Deal room chat interface: modern chat-app bubbles, live typing & read receipts, and clean composer. */
export function ChatPanel({ deal, live, draft, setDraft }: { deal: DealDetail; live: RoomLive; draft: string; setDraft: (v: string) => void }) {
  const qc = useQueryClient();
  const history = useMessages(deal.id);
  const send = useSendMessage(deal.id);
  const [older, setOlder] = useState<{ loading: boolean; error: string | null }>({ loading: false, error: null });
  const endRef = useRef<HTMLDivElement>(null);
  const readSent = useRef(deal.my_last_read_seq);
  const readOnly = deal.status === "abandoned";
  const messages = history.data?.results ?? [];
  const latest = history.data?.latest_seq ?? 0;

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [latest]);

  // Tell the server we have seen everything up to the newest message, once per new message.
  useEffect(() => {
    if (!history.data || latest <= readSent.current) return;
    readSent.current = latest;
    void markRead(deal.id, latest).catch(() => {
      readSent.current = Math.min(readSent.current, deal.my_last_read_seq);
    });
  }, [deal.id, deal.my_last_read_seq, history.data, latest]);

  const loadOlder = async () => {
    const first = messages[0];
    if (!first) return;
    setOlder({ loading: true, error: null });
    try {
      const page = await getMessages(deal.id, { before_seq: first.seq });
      qc.setQueryData<History>(k.messages(deal.id), (h) => {
        const merged = page.results.reduce<History | undefined>((acc, m) => mergeMessage(acc, m), h);
        return merged ? { ...merged, has_more_before: page.has_more_before } : merged;
      });
      setOlder({ loading: false, error: null });
    } catch (e) {
      setOlder({ loading: false, error: dealMessage(e) });
    }
  };

  const text = draft.trim();
  const submit = () => {
    if (!text || text.length > MAX || send.isPending) return;
    send.mutate(text, { onSuccess: () => setDraft("") });
  };

  return (
    <section
      className="flex flex-col overflow-hidden rounded-md border border-outline-variant bg-surface-card shadow-card lg:col-span-8"
      aria-label="Negotiation conversation"
    >
      {/* Chat header */}
      <div className="flex items-center justify-between gap-gutter-sm border-b border-outline-variant bg-surface-card px-gutter-md py-3">
        <div className="flex items-center gap-gutter-sm">
          <span
            aria-hidden="true"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-deep-navy font-label text-label-md text-on-navy"
          >
            {initials(deal.counterpart.full_name)}
          </span>
          <div>
            <h2 className="font-title text-title-md leading-tight">{deal.counterpart.full_name}</h2>
            <p className="text-body-sm capitalize text-on-surface-muted">{deal.counterpart.party}</p>
          </div>
        </div>
        <span
          className={cn(
            "inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 font-label text-label-sm",
            live.state === "open" ? "bg-success-container text-on-success-container" : "bg-surface-muted text-on-surface-muted",
          )}
          role="status"
        >
          <span className={cn("h-2 w-2 rounded-full", live.state === "open" ? "bg-success" : "bg-outline")} aria-hidden="true" />
          {live.state === "open" ? "Live" : live.state === "closed" ? "Offline" : "Reconnecting..."}
        </span>
      </div>

      {/* Chat message canvas */}
      <div className="flex h-[460px] flex-col gap-gutter-sm overflow-y-auto bg-surface p-gutter-md" tabIndex={0} aria-label="Messages">
        {history.isPending ? (
          <Loading label="Loading messages..." />
        ) : history.isError ? (
          <Alert title="Messages did not load">
            {dealMessage(history.error)}{" "}
            <button type="button" className="font-label text-label-lg underline" onClick={() => history.refetch()}>
              Try again
            </button>
          </Alert>
        ) : (
          <>
            {history.data.has_more_before && (
              <Button variant="ghost" className="w-auto self-center" loading={older.loading} loadingLabel="Loading..." onClick={loadOlder}>
                Load earlier messages
              </Button>
            )}
            {older.error && <Alert>{older.error}</Alert>}
            {messages.length === 0 ? (
              <div className="m-auto flex max-w-[34ch] flex-col items-center gap-1 text-center">
                <p className="font-title text-title-md text-on-surface">Start the conversation</p>
                <p className="text-body-sm text-on-surface-muted">
                  Discuss {deal.startup.name}, equity expectations, and milestones with {deal.counterpart.full_name}. Your term sheet and summary will be generated from this chat.
                </p>
              </div>
            ) : (
              <ul className="flex flex-col gap-3">
                {messages.map((m) => (
                  <Bubble key={m.id} m={m} deal={deal} seenByThem={live.theirReadSeq >= m.seq} />
                ))}
              </ul>
            )}
            {live.typing && (
              <p className="px-1 text-body-sm italic text-on-surface-muted" role="status">
                {deal.counterpart.full_name} is typing...
              </p>
            )}
            <div ref={endRef} />
          </>
        )}
      </div>

      {send.isError && (
        <div className="border-t border-outline-variant bg-surface-card px-gutter-md pt-gutter-sm">
          <Alert>{dealMessage(send.error)}</Alert>
        </div>
      )}

      {/* Composer */}
      {readOnly ? (
        <div className="border-t border-outline-variant bg-surface-card p-gutter-md">
          <Alert tone="info">This deal was abandoned, so the conversation is read-only.</Alert>
        </div>
      ) : (
        <form
          className="border-t border-outline-variant bg-surface-card p-gutter-sm sm:px-gutter-md sm:py-3"
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
        >
          <label htmlFor="deal-message" className="sr-only">
            Message to {deal.counterpart.full_name}
          </label>
          <div className="flex items-end gap-gutter-sm">
            <textarea
              id="deal-message"
              value={draft}
              rows={1}
              maxLength={MAX}
              placeholder={`Message ${deal.counterpart.full_name}...`}
              onChange={(e) => {
                setDraft(e.target.value);
                live.sendTyping();
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  submit();
                }
              }}
              className="max-h-32 min-h-[44px] flex-1 resize-none rounded-2xl border border-outline-variant bg-surface px-4 py-2.5 text-body-sm text-on-surface placeholder:text-on-surface-muted focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/20"
            />
            <Button
              type="submit"
              className="h-11 w-auto shrink-0 rounded-full px-4"
              loading={send.isPending}
              loadingLabel="Sending..."
              disabled={!text}
              aria-label="Send"
            >
              <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
                Send <SendHorizontal className="h-4 w-4" aria-hidden="true" />
              </span>
            </Button>
          </div>
          {draft.length > 3500 && (
            <p className="mt-1 text-right text-label-sm tabular-nums text-on-surface-muted">
              {draft.length}/{MAX}
            </p>
          )}
        </form>
      )}
    </section>
  );
}
