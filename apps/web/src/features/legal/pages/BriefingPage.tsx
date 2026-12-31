import type { ReactNode } from "react";
import { useParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { useContract } from "@/features/contracts/hooks";
import { AiGeneratedLabel } from "@/features/platform/components/AiGeneratedLabel";
import { useLoadedConfig } from "@/features/platform/config-context";
import { formatDate } from "@/features/platform/format";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import { ContractFrame } from "../components/ContractFrame";
import { useBriefing } from "../hooks";

function Section({ title, items }: { title: string; items: ReactNode[] }) {
  if (items.length === 0) return null;
  return (
    <section className="flex flex-col gap-gutter-xs">
      <h2 className="font-title text-title-sm">{title}</h2>
      <ul className="list-disc space-y-1 pl-5 text-body-md">
        {items.map((item, index) => <li key={index}>{item}</li>)}
      </ul>
    </section>
  );
}

/** A plain-English explanation of the contract, written for the signed-in party only. */
export function BriefingPage() {
  const { id = "" } = useParams();
  const config = useLoadedConfig();
  const contract = useContract(id);
  const briefing = useBriefing(id);
  if (contract.isPending || briefing.isPending) return <Loading label="Opening your briefing..." />;
  const error = contract.error ?? briefing.error;
  if (error || !contract.data)
    return <LoadError error={error} onRetry={() => Promise.all([contract.refetch(), briefing.refetch()])} what="Your briefing" />;
  const b = briefing.data;
  const version = contract.data.version;
  // `Date` reads a bare day as UTC midnight, which is the day before in the Americas.
  const day = (date: string) => formatDate(`${date}T00:00:00`);
  return (
    <ContractFrame id={id} title={`Your private briefing · ${contract.data.title}`}>
      <Alert tone="info">{b?.disclaimer ?? config.texts.legal_disclaimer}</Alert>
      {!b ? (
        <p role="status" className="text-body-md text-on-surface-muted">
          Your briefing is being prepared. It is written after each draft and appears here by itself.
        </p>
      ) : (
        <article className="flex max-w-[80ch] flex-col gap-gutter-lg rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
          <div className="flex flex-wrap items-center gap-gutter-sm text-body-sm text-on-surface-muted">
            <AiGeneratedLabel /> <span>Draft v{b.contract_version} · Only you can see this</span>
          </div>
          {b.contract_version < version && (
            <Alert tone="warning">{`This briefing describes version ${b.contract_version}, but the contract is now at version ${version}. A new briefing is on its way.`}</Alert>
          )}
          <Section title="What protects you" items={b.protections} />
          <Section title="What you must do" items={b.obligations} />
          <Section title="What could go wrong" items={b.risks} />
          <Section title="Dates to remember" items={b.deadlines.map((row) => <>{row.label}: <time dateTime={row.date}>{day(row.date)}</time></>)} />
          <Section title="What happens if" items={b.scenarios.map((row) => <><span className="font-label text-label-lg">{row.if}</span> <span className="block">{row.then}</span></>)} />
          <section className="flex flex-col gap-gutter-xs">
            <h2 className="font-title text-title-sm">In plain words</h2>
            <p className="whitespace-pre-wrap text-body-md">{b.plain_text.replace(b.disclaimer, "").trim()}</p>
          </section>
        </article>
      )}
    </ContractFrame>
  );
}
