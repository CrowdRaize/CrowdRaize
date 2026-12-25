import { Check, CircleDashed, Plus } from "lucide-react";
import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { cn } from "@/lib/cn";
import { formatUsd } from "@/features/startups/money";
import { Loading } from "@/features/startups/components/LoadState";
import { dealMessage } from "../errors";
import { useAgreeTerm, useAllowedTerms, useProposeTerm, useRemoveTerm, useTerms } from "../hooks";
import { TERM_KIND, TERM_STATE_LABEL, displayTerm, termLabel } from "../terms";
import type { DealDetail, Term } from "../types";
import { TermEditor } from "./TermEditor";

const TERM_ORDER = Object.keys(TERM_KIND);
const TONE = {
  pending: "bg-warning-container text-on-warning-container",
  under_discussion: "bg-primary-container text-on-primary-container",
  confirmed: "bg-success-container text-on-success-container",
} as const;

function RowDetail({ term }: { term: Term }) {
  const rows = Array.isArray(term.value) ? term.value : [];
  const kind = TERM_KIND[term.key]?.kind;
  if (kind === "list") {
    return <ul className="ml-gutter-md list-disc text-body-sm text-on-surface-muted">{rows.map((r, i) => <li key={i}>{String(r)}</li>)}</ul>;
  }
  if (kind !== "phases" && kind !== "milestones") return null;
  return (
    <ol className="flex flex-col gap-1 text-body-sm text-on-surface-muted">
      {rows.map((r, i) => {
        const o = r as Record<string, unknown>;
        return (
          <li key={i} className="flex justify-between gap-gutter-sm">
            <span>{kind === "milestones" ? `${o.seq}. ${String(o.title)}` : `Payment ${o.seq}`} · {String(o.due_date)}</span>
            <span className="tabular-nums">{formatUsd(Number(kind === "milestones" ? o.release_amount : o.amount))}</span>
          </li>
        );
      })}
    </ol>
  );
}

function TermRow({ deal, term, locked }: { deal: DealDetail; term: Term; locked: boolean }) {
  // The editor belongs to one version: when the term changes underneath it, the editor closes and the new value shows.
  const [editingVersion, setEditingVersion] = useState<number | null>(null);
  const editing = editingVersion === term.version;
  const propose = useProposeTerm(deal.id);
  const agree = useAgreeTerm(deal.id);
  const remove = useRemoveTerm(deal.id);
  const mine = deal.my_party === "founder" ? term.founder_agreed : term.investor_agreed;
  const theirs = deal.my_party === "founder" ? term.investor_agreed : term.founder_agreed;
  const error = [propose, agree, remove].find((m) => m.isError)?.error;
  const nested = TERM_KIND[term.key]?.kind;
  const hasDetail = nested === "phases" || nested === "milestones" || nested === "list";

  return (
    <li className="flex flex-col gap-gutter-xs border-b border-outline-variant py-gutter-sm last:border-b-0">
      <div className="flex items-start justify-between gap-gutter-sm">
        <div className="min-w-0">
          <p className="text-body-sm text-on-surface-muted">{term.label}</p>
          <p className="break-words font-title text-title-md tabular-nums">{displayTerm(term.key, term.value)}</p>
        </div>
        <span className={cn("shrink-0 rounded-full px-2 py-0.5 font-label text-label-sm", TONE[term.state])}>{TERM_STATE_LABEL[term.state]}</span>
      </div>
      {hasDetail && <RowDetail term={term} />}
      <p className="flex flex-wrap items-center gap-x-gutter-md text-label-sm text-on-surface-muted">
        <span className="inline-flex items-center gap-1">
          {mine ? <Check className="h-3.5 w-3.5 text-success" aria-hidden="true" /> : <CircleDashed className="h-3.5 w-3.5" aria-hidden="true" />}
          {mine ? "You agreed" : "You have not agreed"}
        </span>
        <span className="inline-flex items-center gap-1">
          {theirs ? <Check className="h-3.5 w-3.5 text-success" aria-hidden="true" /> : <CircleDashed className="h-3.5 w-3.5" aria-hidden="true" />}
          {theirs ? `${deal.counterpart.full_name} agreed` : `Waiting for ${deal.counterpart.full_name}`}
        </span>
      </p>
      {error !== undefined && <Alert>{dealMessage(error)}</Alert>}
      {editing ? (
        <TermEditor
          termKey={term.key}
          label={term.label}
          initial={term.value}
          submitLabel="Propose this change"
          pending={propose.isPending}
          onCancel={() => setEditingVersion(null)}
          onSubmit={(value) => propose.mutate({ key: term.key, value, base_version: term.version }, { onSuccess: () => setEditingVersion(null) })}
        />
      ) : (
        !locked && (
          <div className="flex flex-wrap gap-gutter-xs">
            {!mine && (
              <Button className="min-h-9 w-auto px-gutter-md py-1" loading={agree.isPending} loadingLabel="Agreeing..." onClick={() => agree.mutate({ key: term.key, version: term.version })}>
                Agree
              </Button>
            )}
            <Button variant="secondary" className="min-h-9 w-auto px-gutter-md py-1" onClick={() => setEditingVersion(term.version)}>
              Counter
            </Button>
            <Button variant="ghost" className="min-h-9 w-auto px-gutter-md py-1 text-error hover:bg-error-container" loading={remove.isPending} loadingLabel="Removing..." onClick={() => remove.mutate({ key: term.key, version: term.version })}>
              Remove
            </Button>
          </div>
        )
      )}
    </li>
  );
}

function AddTerm({ deal, existing }: { deal: DealDetail; existing: Set<string> }) {
  const allowed = useAllowedTerms(deal.id);
  const propose = useProposeTerm(deal.id);
  const [key, setKey] = useState("");
  const [open, setOpen] = useState(false);
  const options = (allowed.data?.allowed_term_keys ?? []).filter((x) => !existing.has(x));
  if (!open) {
    return (
      <Button variant="secondary" className="w-auto self-start" onClick={() => setOpen(true)} disabled={allowed.isPending || options.length === 0}>
        <Plus className="h-4 w-4" aria-hidden="true" /> Propose a term
      </Button>
    );
  }
  const labelOf = termLabel;
  return (
    <div className="flex flex-col gap-gutter-sm rounded border border-outline-variant bg-surface p-gutter-sm">
      <label htmlFor="new-term-key" className="font-label text-label-md">
        Term
      </label>
      <select
        id="new-term-key"
        value={key}
        onChange={(e) => setKey(e.target.value)}
        className="min-h-[44px] w-full rounded border border-outline-variant bg-surface-card px-gutter-md text-body-md focus:border-electric-blue focus:outline-none focus:ring-2 focus:ring-electric-blue/20"
      >
        <option value="">Choose a term...</option>
        {options.map((x) => (
          <option key={x} value={x}>
            {labelOf(x)}
          </option>
        ))}
      </select>
      {key && (
        <TermEditor
          key={key}
          termKey={key}
          label={labelOf(key)}
          submitLabel="Propose term"
          pending={propose.isPending}
          serverError={propose.isError ? dealMessage(propose.error) : null}
          onCancel={() => {
            setOpen(false);
            setKey("");
          }}
          onSubmit={(value) =>
            propose.mutate(
              { key, value },
              {
                onSuccess: () => {
                  setOpen(false);
                  setKey("");
                },
              },
            )
          }
        />
      )}
      {!key && (
        <Button variant="secondary" className="w-auto self-start" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      )}
    </div>
  );
}

/** Stitch v2_12 part 2: the shared terms. Both parties see the same list; a term is confirmed once both have agreed to its current version. */
export function TermsPanel({ deal }: { deal: DealDetail }) {
  const q = useTerms(deal.id);
  if (q.isPending) return <Panel><Loading label="Loading terms..." /></Panel>;
  if (q.isError) {
    return (
      <Panel>
        <Alert title="Terms did not load">
          {dealMessage(q.error)}{" "}
          <button type="button" className="font-label text-label-lg underline" onClick={() => q.refetch()}>
            Try again
          </button>
        </Alert>
      </Panel>
    );
  }
  const terms = [...q.data.terms].sort((a, b) => TERM_ORDER.indexOf(a.key) - TERM_ORDER.indexOf(b.key));
  const locked = q.data.locked;
  const confirmed = terms.filter((t) => t.state === "confirmed").length;
  return (
    <Panel
      aside={
        <span className="font-label text-label-sm text-on-surface-muted tabular-nums">
          {confirmed} of {terms.length} confirmed
        </span>
      }
    >
      {locked && <Alert tone="info">Terms are locked because the deal is {deal.status === "abandoned" ? "abandoned" : "past the negotiation stage"}.</Alert>}
      {terms.length === 0 ? (
        <p className="text-body-sm text-on-surface-muted">No terms yet. Propose the first one, for example the instrument or the investment amount.</p>
      ) : (
        <ul>
          {terms.map((t) => (
            <TermRow key={t.key} deal={deal} term={t} locked={locked} />
          ))}
        </ul>
      )}
      {!locked && <AddTerm deal={deal} existing={new Set(terms.map((t) => t.key))} />}
    </Panel>
  );
}

function Panel({ children, aside }: { children: React.ReactNode; aside?: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-gutter-sm rounded-md border border-outline-variant bg-surface-card p-gutter-md shadow-card lg:col-span-4" aria-label="Investment terms">
      <div className="flex items-center justify-between border-b border-outline-variant pb-gutter-xs">
        <h2 className="font-title text-title-md">Investment terms</h2>
        {aside}
      </div>
      {children}
    </section>
  );
}
