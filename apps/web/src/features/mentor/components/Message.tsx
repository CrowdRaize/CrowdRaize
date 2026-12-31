import { AiGeneratedLabel } from "@/features/platform/components/AiGeneratedLabel";
import { formatWhen } from "@/features/platform/format";
import type { ActionItem, Citation, ItemStatus, MentorMessage, MentorRoute } from "../types";
import { StepList } from "./StepList";

const ROUTE_NOTE: Record<MentorRoute, string> = {
  kb: "Based on your startup's material and our knowledge base.",
  web: "Based on a web search. Check the sources before you rely on them.",
  none: "No source material was found for this question.",
};

const safeUrl = (url?: string) => (url && /^https?:\/\//i.test(url) ? url : null);

function Sources({ citations }: { citations: Citation[] }) {
  return (
    <details className="text-body-sm text-on-surface-muted">
      <summary className="cursor-pointer font-label text-label-md text-primary">Sources ({citations.length})</summary>
      <ul className="mt-gutter-sm flex flex-col gap-gutter-sm">
        {citations.map((c, i) => {
          const url = c.type === "web" ? safeUrl(c.url) : null;
          return (
            <li key={`${c.ref}-${i}`} className="break-words">
              {url ? (
                <a href={url} target="_blank" rel="noopener noreferrer" className="font-label text-label-md text-primary underline">
                  {c.title}
                </a>
              ) : (
                <span className="font-label text-label-md text-on-surface">{c.title}</span>
              )}
              <span className="block">{c.snippet}</span>
            </li>
          );
        })}
      </ul>
    </details>
  );
}

export const UserBubble = ({ text }: { text: string }) => (
  <div data-question className="max-w-[85%] self-end whitespace-pre-wrap break-words rounded-md bg-primary px-3 py-2 text-body-md text-on-primary">{text}</div>
);

type Props = { message: MentorMessage; items: Map<string, ActionItem>; busyId: string | null; onSet: (itemId: string, status: ItemStatus) => void };

export function Message({ message: m, items, busyId, onSet }: Props) {
  if (m.role === "user") return <UserBubble text={m.content} />;
  return (
    <article aria-label="Mentor answer" className="flex w-full max-w-[72ch] flex-col gap-gutter-sm self-start rounded-md bg-surface-card p-gutter-md shadow-card">
      <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
        <AiGeneratedLabel />
        <time dateTime={m.created_at} className="text-body-sm text-on-surface-muted">
          {formatWhen(m.created_at)}
        </time>
      </div>
      <p className="whitespace-pre-wrap break-words text-body-md">{m.content}</p>
      {m.steps.length > 0 && <StepList steps={m.steps} items={items} busyId={busyId} onSet={onSet} />}
      {m.route && <p className="text-body-sm text-on-surface-muted">{ROUTE_NOTE[m.route]}</p>}
      {m.citations.length > 0 && <Sources citations={m.citations} />}
    </article>
  );
}
