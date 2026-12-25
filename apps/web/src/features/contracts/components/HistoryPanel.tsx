import { Button } from "@/components/ui/Button";
import { Alert } from "@/components/ui/Alert";
import { Loading } from "@/features/startups/components/LoadState";
import { contractMessage } from "../errors";
import { useHistory } from "../hooks";
import { STATUS_LABEL } from "../constants";

/** Every state change, oldest first, from the contract's append-only history. */
export function HistoryPanel({ id }: { id: string }) {
  const q = useHistory(id);
  const items = q.data?.pages.flatMap((p) => p.results) ?? [];
  return (
    <section id="history" aria-labelledby="h-history" className="border-t border-outline-variant pt-gutter-md">
      <h2 id="h-history" className="font-headline text-headline-sm">Contract history</h2>
      {q.isPending ? (
        <Loading label="Loading history..." />
      ) : q.isError ? (
        <Alert>{contractMessage(q.error)}</Alert>
      ) : (
        <ol className="mt-gutter-sm flex flex-col gap-gutter-sm">
          {items.map((t) => (
            <li key={t.id} className="flex flex-col gap-0.5 border-l-2 border-outline-variant pl-gutter-sm text-body-sm">
              <p className="font-label text-label-lg">{t.label}</p>
              <p className="text-on-surface-muted">
                {t.from_status ? `${STATUS_LABEL[t.from_status]} → ` : ""}
                {STATUS_LABEL[t.to_status]} · {new Date(t.created_at).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" })}
              </p>
              {t.reason && <p className="text-on-surface-muted">Reason: {t.reason}</p>}
            </li>
          ))}
        </ol>
      )}
      {q.hasNextPage && (
        <Button variant="secondary" className="mt-gutter-sm w-auto" loading={q.isFetchingNextPage} loadingLabel="Loading..." onClick={() => q.fetchNextPage()}>
          Load more
        </Button>
      )}
    </section>
  );
}
