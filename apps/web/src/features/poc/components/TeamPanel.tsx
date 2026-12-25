import { type FormEvent, useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { formatDate } from "@/features/platform/format";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import type { Member } from "../types";
import { pocMessage } from "../errors";
import { useInvite, useMembers, useRemoveMember } from "../hooks";

/** The people who can edit this demo: one owner and up to ten editors. Only the owner invites and removes. */
export function TeamPanel({ startupId, meId }: { startupId: string; meId: string }) {
  const q = useMembers(startupId);
  const invite = useInvite(startupId);
  const remove = useRemoveMember(startupId);
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const members: Member[] = q.data?.results ?? [];
  const owner = members.some((m) => m.user_id === meId && m.role === "owner");
  const error = [invite, remove].find((m) => m.isError)?.error;

  function submit(e: FormEvent) {
    e.preventDefault();
    setSent(null);
    invite.mutate(email.trim(), { onSuccess: (r) => { setSent(r.message); setEmail(""); } });
  }

  return (
    <section aria-labelledby="h-team" className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg">
      <div>
        <h2 id="h-team" className="font-headline text-headline-sm">Team</h2>
        <p className="text-body-sm text-on-surface-muted">Editors can change the demo. Only the owner can publish.</p>
      </div>
      {error !== undefined && <Alert>{pocMessage(error)}</Alert>}
      {q.isPending ? <Loading label="Loading your team..." /> : q.isError ? <LoadError error={q.error} onRetry={() => q.refetch()} what="Your team" /> : (
        <ul className="divide-y divide-outline-variant">
          {members.map((m) => (
            <li key={m.user_id} className="flex flex-wrap items-center justify-between gap-gutter-sm py-2 first:pt-0 last:pb-0">
              <div>
                <p className="font-medium">{m.full_name}{m.user_id === meId && <span className="text-on-surface-muted"> (you)</span>}</p>
                <p className="text-body-sm text-on-surface-muted">{m.role === "owner" ? "Owner" : "Editor"} · joined {formatDate(m.joined_at)}</p>
              </div>
              {owner && m.role !== "owner" && <button type="button" onClick={() => remove.mutate(m.user_id)} aria-label={`Remove ${m.full_name}`} className="font-label text-label-md text-error hover:underline">Remove</button>}
            </li>
          ))}
        </ul>
      )}
      {owner && (
        <form onSubmit={submit} className="flex flex-col gap-gutter-sm border-t border-outline-variant pt-gutter-md" aria-label="Invite an editor">
          {sent && <Alert tone="success">{sent}</Alert>}
          <TextField label="Invite an editor by email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="teammate@company.com" />
          <Button type="submit" className="w-auto self-start" disabled={!email.trim()} loading={invite.isPending} loadingLabel="Sending...">Send invite</Button>
        </form>
      )}
    </section>
  );
}
