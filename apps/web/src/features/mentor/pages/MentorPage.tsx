import { Loader2, Send } from "lucide-react";
import { type FormEvent, type KeyboardEvent, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { useLoadedConfig } from "@/features/platform/config-context";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { TextArea } from "@/features/startups/components/StartupFields";
import { useStartup } from "@/features/startups/hooks";
import type { Startup } from "@/features/startups/types";
import { ItemsPanel } from "../components/ItemsPanel";
import { Message, UserBubble } from "../components/Message";
import { mentorMessage } from "../errors";
import { useAsk, useHistory, useItems, useSetItemStatus } from "../hooks";
import type { ItemStatus } from "../types";

const MAX = 2000;
const STARTERS = ["What should I focus on this month?", "How do I run customer discovery interviews?", "What do investors expect to see at my stage?"];

export function MentorPage() {
  const { startupId = "" } = useParams();
  const startup = useStartup(startupId);
  if (startup.isPending) return <Loading label="Loading your mentor..." />;
  if (startup.isError) return <LoadError error={startup.error} onRetry={() => startup.refetch()} what="Your mentor" />;
  return <Mentor key={startupId} startup={startup.data} />; // keyed: a draft for one startup never shows in another
}

function Mentor({ startup }: { startup: Startup }) {
  const { texts } = useLoadedConfig();
  const history = useHistory(startup.id);
  const items = useItems(startup.id);
  const setStatus = useSetItemStatus(startup.id);
  const [draft, setDraft] = useState("");
  const [live, setLive] = useState("");
  const ask = useAsk(startup.id, (text) => setLive((t) => t + text));
  const log = useRef<HTMLDivElement>(null);

  const messages = useMemo(() => (history.data?.pages.flatMap((p) => p.results) ?? []).reverse(), [history.data]);
  const byId = useMemo(() => new Map(items.data?.map((i) => [i.id, i])), [items.data]);
  const newestId = messages.at(-1)?.id;
  const busyId = setStatus.isPending ? setStatus.variables.itemId : null;

  // Put the latest question at the top, so its answer is read from the start. Loading earlier messages does not move the view.
  useEffect(() => {
    const box = log.current;
    const latest = [...(box?.querySelectorAll<HTMLElement>("[data-question]") ?? [])].at(-1);
    if (box && latest) box.scrollTop += latest.getBoundingClientRect().top - box.getBoundingClientRect().top - 16;
  }, [newestId, ask.isPending]);

  function send(text: string) {
    const question = text.trim();
    if (!question || ask.isPending) return;
    setLive("");
    ask.mutate(question, { onSuccess: () => setDraft("") }); // on failure the question stays in the box
  }
  function onKeyDown(e: KeyboardEvent) {
    if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing) return;
    e.preventDefault();
    send(draft);
  }
  const onSet = (itemId: string, status: ItemStatus) => setStatus.mutate({ itemId, status });

  return (
    <div className="flex flex-col gap-gutter-lg">
      <div>
        <Link to="/mentor" className="font-label text-label-md text-primary hover:underline">
          ← All startups
        </Link>
        <h1 className="mt-1 break-words font-headline text-headline-md">Mentor for {startup.name}</h1>
        <p className="max-w-[75ch] text-body-md text-on-surface-muted">Only you can see this conversation. {texts.ai_info_disclaimer}</p>
      </div>

      <div className="grid grid-cols-1 items-start gap-gutter-lg lg:grid-cols-[minmax(0,1fr)_340px]">
        <section aria-label="Conversation with your mentor" className="flex min-w-0 flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-md shadow-card">
          {history.isPending ? (
            <Loading label="Loading the conversation..." />
          ) : history.isError && !history.data ? (
            <LoadError error={history.error} onRetry={() => history.refetch()} what="The conversation" />
          ) : (
            <div ref={log} role="log" aria-label="Conversation" tabIndex={0} className="flex h-[min(56vh,640px)] flex-col gap-gutter-md overflow-y-auto rounded border border-outline-variant bg-surface p-gutter-md">
              {history.hasNextPage && (
                <Button variant="ghost" className="w-auto self-center" loading={history.isFetchingNextPage} loadingLabel="Loading..." onClick={() => history.fetchNextPage()}>
                  Load earlier messages
                </Button>
              )}
              {messages.length === 0 && !ask.isPending && (
                <div className="flex flex-col items-start gap-gutter-sm">
                  <p className="text-body-md">Ask about fundraising, product, customers or planning. Every answer ends with up to five steps you can tick off.</p>
                  {STARTERS.map((q) => (
                    <Button key={q} variant="secondary" className="w-auto text-left" onClick={() => send(q)}>
                      {q}
                    </Button>
                  ))}
                </div>
              )}
              {messages.map((m) => (
                <Message key={m.id} message={m} items={byId} busyId={busyId} onSet={onSet} />
              ))}
              {ask.isPending && (
                <>
                  <UserBubble text={ask.variables} />
                  {live ? (
                    <p className="max-w-[72ch] whitespace-pre-wrap break-words rounded-md bg-surface-card p-gutter-md text-body-md shadow-card">{live}</p>
                  ) : (
                    <p role="status" className="flex items-center gap-2 text-body-sm text-on-surface-muted">
                      <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> Your mentor is thinking...
                    </p>
                  )}
                </>
              )}
            </div>
          )}

          {ask.isError && <Alert>{mentorMessage(ask.error)}</Alert>}
          <form
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              send(draft);
            }}
            className="flex flex-col gap-gutter-sm"
          >
            <TextArea label="Your question" rows={3} maxLength={MAX} value={draft} onChange={(e) => setDraft(e.target.value)} onKeyDown={onKeyDown} />
            <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
              <span className="text-body-sm tabular-nums text-on-surface-muted">
                {draft.length}/{MAX}. Enter sends, Shift+Enter adds a line.
              </span>
              <Button type="submit" className="w-auto" disabled={!draft.trim()} loading={ask.isPending} loadingLabel="Sending...">
                <span className="inline-flex items-center gap-2">
                  <Send className="h-4 w-4" aria-hidden="true" /> Ask
                </span>
              </Button>
            </div>
          </form>
        </section>

        <div className="flex flex-col gap-gutter-sm">
          {setStatus.isError && <Alert>{mentorMessage(setStatus.error)}</Alert>}
          <ItemsPanel query={items} busyId={busyId} onSet={onSet} />
        </div>
      </div>
    </div>
  );
}
